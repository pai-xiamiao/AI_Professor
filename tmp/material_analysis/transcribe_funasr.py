#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from funasr import AutoModel
from funasr.utils.postprocess_utils import rich_transcription_postprocess


MODEL_ROOT = Path("/Users/paipai/.cache/modelscope/hub/models")
ASR_MODEL = MODEL_ROOT / "iic/speech_seaco_paraformer_large_asr_nat-zh-cn-16k-common-vocab8404-pytorch"
VAD_MODEL = MODEL_ROOT / "iic/speech_fsmn_vad_zh-cn-16k-common-pytorch"
PUNC_MODEL = MODEL_ROOT / "iic/punc_ct-transformer_cn-en-common-vocab471067-large"
SPK_MODEL = MODEL_ROOT / "iic/speech_campplus_sv_zh-cn_16k-common"
DEFAULT_HOTWORD = (
    "AFA5 20 AFABoot 20 Spring AI 20 AAC 20 MCP 20 Java 20 JVM 20 "
    "Kubernetes 20 Docker 20 OIO 20 NIO 20 StarUML 20 OBASE 20 "
    "MySQL 20 JUnit 20 Redis 20 Maven 20"
)


def json_default(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.floating):
        return float(value)
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def format_timestamp(milliseconds: int | float) -> str:
    total_seconds = max(0.0, float(milliseconds) / 1000)
    hours = int(total_seconds // 3600)
    minutes = int((total_seconds % 3600) // 60)
    seconds = total_seconds % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:06.3f}"


def load_audio(path: Path, max_seconds: float | None) -> tuple[np.ndarray, int, dict[str, float]]:
    audio, sample_rate = sf.read(path, dtype="float32", always_2d=True)
    mono = audio.mean(axis=1)
    if max_seconds is not None:
        mono = mono[: int(max_seconds * sample_rate)]

    rms = float(np.sqrt(np.mean(mono**2))) if mono.size else 0.0
    peak = float(np.max(np.abs(mono))) if mono.size else 0.0
    target_rms = 10 ** (-28 / 20)
    gain = min(target_rms / max(rms, 1e-12), 16.0)
    normalized = np.clip(mono * gain, -0.98, 0.98)
    return normalized, sample_rate, {"rms": rms, "peak": peak, "gain": gain}


def transcript_lines(result: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for item in result:
        sentence_info = item.get("sentence_info") or []
        if sentence_info:
            for segment in sentence_info:
                text = segment.get("sentence") or segment.get("text") or ""
                text = rich_transcription_postprocess(text).strip()
                if not text:
                    continue
                start = format_timestamp(segment.get("start", 0))
                end = format_timestamp(segment.get("end", segment.get("start", 0)))
                speaker_id = segment.get("spk")
                speaker = f"说话人{speaker_id}" if speaker_id is not None else "说话人?"
                lines.append(f"[{start} --> {end}] {speaker}：{text}")
        else:
            text = rich_transcription_postprocess(item.get("text", "")).strip()
            if text:
                lines.append(text)
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline FunASR transcription using cached local models.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--prefix", default="会议音频")
    parser.add_argument("--max-seconds", type=float)
    parser.add_argument("--hotword", default=DEFAULT_HOTWORD)
    args = parser.parse_args()

    missing = [path for path in (ASR_MODEL, VAD_MODEL, PUNC_MODEL, SPK_MODEL) if not path.exists()]
    if missing:
        raise FileNotFoundError("missing cached models: " + ", ".join(str(path) for path in missing))
    args.output_dir.mkdir(parents=True, exist_ok=True)

    audio, sample_rate, level_info = load_audio(args.input, args.max_seconds)
    print(
        f"audio: {len(audio) / sample_rate:.3f}s, {sample_rate}Hz, "
        f"gain={level_info['gain']:.2f}x",
        flush=True,
    )
    model = AutoModel(
        model=str(ASR_MODEL),
        vad_model=str(VAD_MODEL),
        vad_kwargs={
            "speech_noise_thres": 0.3,
            "max_end_silence_time": 1200,
            "max_single_segment_time": 30000,
        },
        punc_model=str(PUNC_MODEL),
        spk_model=str(SPK_MODEL),
        device="cpu",
        disable_update=True,
        disable_pbar=False,
    )
    print("models loaded; transcribing...", flush=True)
    result = model.generate(input=audio, hotword=args.hotword)

    suffix = "样本60秒" if args.max_seconds == 60 else "完整"
    raw_json_path = args.output_dir / f"{args.prefix}_{suffix}_原始结果.json"
    transcript_path = args.output_dir / f"{args.prefix}_{suffix}_原始转写.txt"
    run_info_path = args.output_dir / f"{args.prefix}_{suffix}_运行信息.json"
    raw_json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=json_default),
        encoding="utf-8",
    )
    transcript_path.write_text("\n".join(transcript_lines(result)) + "\n", encoding="utf-8")
    run_info = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "input": str(args.input.resolve()),
        "duration_seconds": len(audio) / sample_rate,
        "sample_rate": sample_rate,
        "normalization": level_info,
        "model": str(ASR_MODEL),
        "vad_model": str(VAD_MODEL),
        "punc_model": str(PUNC_MODEL),
        "speaker_model": str(SPK_MODEL),
        "hotword": args.hotword,
        "post_editing": False,
    }
    run_info_path.write_text(json.dumps(run_info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"transcript: {transcript_path}", flush=True)
    print(f"raw json: {raw_json_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
