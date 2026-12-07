#!/usr/bin/env node
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require(
  "/Users/paipai/Documents/PARA/01_Projects/deepseek-harness/node_modules/.pnpm/playwright@1.61.1/node_modules/playwright"
);

const [inputArg, outputArg, durationArg] = process.argv.slice(2);
if (!inputArg || !outputArg) {
  console.error("usage: decode_with_chrome.cjs input output.wav [duration_seconds]");
  process.exit(2);
}

const input = path.resolve(inputArg);
const output = path.resolve(outputArg);
const durationSeconds = durationArg ? Number(durationArg) : null;
if (durationSeconds !== null && (!Number.isFinite(durationSeconds) || durationSeconds <= 0)) {
  console.error("duration_seconds must be positive");
  process.exit(2);
}

function writeString(view, offset, value) {
  for (let index = 0; index < value.length; index += 1) {
    view.setUint8(offset + index, value.charCodeAt(index));
  }
}

(async () => {
  const browser = await chromium.launch({
    executablePath: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    headless: true,
    args: ["--allow-file-access-from-files", "--autoplay-policy=no-user-gesture-required"],
  });
  const context = await browser.newContext({ acceptDownloads: true });
  const page = await context.newPage();
  page.on("console", (message) => console.log(message.text()));
  const helperUrl = pathToFileURL(path.join(__dirname, "decode_audio.html")).href;
  await page.goto(helperUrl);

  const downloadPromise = page.waitForEvent("download", { timeout: 300_000 });
  const metadata = await page.evaluate(
    async ({ sourceUrl, durationSeconds, outputName }) => {
      const response = await fetch(sourceUrl);
      if (!response.ok) throw new Error(`failed to read source: ${response.status}`);
      const encoded = await response.arrayBuffer();
      const audioContext = new AudioContext();
      const decoded = await audioContext.decodeAudioData(encoded);
      const chosenDuration = Math.min(decoded.duration, durationSeconds ?? decoded.duration);
      const targetRate = 16000;
      const targetFrames = Math.ceil(chosenDuration * targetRate);
      const offline = new OfflineAudioContext(1, targetFrames, targetRate);
      const source = offline.createBufferSource();
      source.buffer = decoded;
      source.connect(offline.destination);
      source.start(0, 0, chosenDuration);
      const rendered = await offline.startRendering();
      const samples = rendered.getChannelData(0);

      const wav = new ArrayBuffer(44 + samples.length * 2);
      const view = new DataView(wav);
      const writeText = (offset, value) => {
        for (let index = 0; index < value.length; index += 1) {
          view.setUint8(offset + index, value.charCodeAt(index));
        }
      };
      writeText(0, "RIFF");
      view.setUint32(4, 36 + samples.length * 2, true);
      writeText(8, "WAVE");
      writeText(12, "fmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, targetRate, true);
      view.setUint32(28, targetRate * 2, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      writeText(36, "data");
      view.setUint32(40, samples.length * 2, true);
      let offset = 44;
      for (const sample of samples) {
        const clamped = Math.max(-1, Math.min(1, sample));
        view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
        offset += 2;
      }

      const blobUrl = URL.createObjectURL(new Blob([wav], { type: "audio/wav" }));
      const link = document.createElement("a");
      link.href = blobUrl;
      link.download = outputName;
      document.body.appendChild(link);
      link.click();
      return {
        sourceDuration: decoded.duration,
        sourceRate: decoded.sampleRate,
        sourceChannels: decoded.numberOfChannels,
        outputDuration: chosenDuration,
        outputRate: targetRate,
        outputFrames: targetFrames,
      };
    },
    {
      sourceUrl: pathToFileURL(input).href,
      durationSeconds,
      outputName: path.basename(output),
    }
  );

  const download = await downloadPromise;
  await download.saveAs(output);
  console.log(JSON.stringify(metadata));
  await browser.close();
})().catch((error) => {
  console.error(error.stack || String(error));
  process.exit(1);
});
