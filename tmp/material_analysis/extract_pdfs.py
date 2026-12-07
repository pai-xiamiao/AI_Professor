from pathlib import Path
import sys

import pdfplumber


def extract_pdf(source: Path, output_dir: Path) -> tuple[int, int]:
    output_dir.mkdir(parents=True, exist_ok=True)
    chunks: list[str] = []
    with pdfplumber.open(source) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            text = page.extract_text(x_tolerance=2, y_tolerance=3) or ""
            chunks.append(f"\n\n===== PAGE {page_number} =====\n\n{text.strip()}")
        page_count = len(pdf.pages)
    output_path = output_dir / f"{source.stem}.txt"
    combined = "".join(chunks).lstrip()
    output_path.write_text(combined, encoding="utf-8")
    return page_count, len(combined)


def main() -> None:
    output_dir = Path(sys.argv[1])
    sources = [Path(arg) for arg in sys.argv[2:]]
    for source in sources:
        pages, characters = extract_pdf(source, output_dir)
        print(f"{source.name}\tpages={pages}\tchars={characters}")


if __name__ == "__main__":
    main()
