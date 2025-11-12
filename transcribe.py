import argparse
import sys
import shutil
from pathlib import Path
import os
import json
import requests

# Simple, dependency-friendly transcript generator for an MP4 (or audio file).
# It supports two backends: faster-whisper (recommended) or openai-whisper.
# Both require ffmpeg to be installed and available on PATH.
#
# Install one of the engines:
#   - Recommended (no PyTorch needed):
#       pip install faster-whisper
#   - Alternative (requires PyTorch):
#       pip install openai-whisper
#       pip install torch --index-url https://download.pytorch.org/whl/cpu
#
# Install ffmpeg on Windows (choose one):
#   - winget install Gyan.FFmpeg
#   - choco install ffmpeg
#   - Or download from https://www.gyan.dev/ffmpeg/builds/ and add ffmpeg/bin to PATH
#
# Usage examples:
#   python transcribe.py
#   python transcribe.py -i "d:\\Development\\Scripts\\video-to-audio\\vid.mp4" -m small
#   python transcribe.py -i "d:\\Development\\Scripts\\video-to-audio\\vid.mp4" --engine faster --translate


def format_timestamp(seconds: float) -> str:
    """Format seconds as SRT timestamp: HH:MM:SS,mmm."""
    if seconds is None:
        seconds = 0.0
    ms_total = int(round(seconds * 1000))
    hours = ms_total // (3600 * 1000)
    ms_total %= 3600 * 1000
    minutes = ms_total // (60 * 1000)
    ms_total %= 60 * 1000
    secs = ms_total // 1000
    millis = ms_total % 1000
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def write_srt(segments, srt_path: Path):
    """Write segments to an .srt file."""
    with srt_path.open("w", encoding="utf-8") as f:
        for i, seg in enumerate(segments, start=1):
            start = format_timestamp(seg.get("start"))
            end = format_timestamp(seg.get("end"))
            text = seg.get("text", "").strip()
            f.write(f"{i}\n")
            f.write(f"{start} --> {end}\n")
            f.write(f"{text}\n\n")


def write_txt(segments, txt_path: Path):
    """Write a plain text transcript (concatenated segments)."""
    text = " ".join((seg.get("text") or "").strip() for seg in segments).strip()
    with txt_path.open("w", encoding="utf-8") as f:
        f.write(text + "\n")

def contains_script(text: str, start: int, end: int) -> bool:
    for ch in text:
        o = ord(ch)
        if start <= o <= end:
            return True
    return False

def romanize_text(text: str) -> str:
    if not text:
        return text
    def script_of(ch: str):
        o = ord(ch)
        if 0x0900 <= o <= 0x097F:
            return "dev"
        if (0x0600 <= o <= 0x06FF) or (0x0750 <= o <= 0x077F) or (0x08A0 <= o <= 0x08FF):
            return "ar"
        return None
    out = []
    i = 0
    n = len(text)
    while i < n:
        s = script_of(text[i])
        if s is None:
            out.append(text[i])
            i += 1
        else:
            j = i + 1
            while j < n and script_of(text[j]) == s:
                j += 1
            chunk = text[i:j]
            if s == "dev":
                try:
                    from aksharamukha.transliterate import process  # type: ignore
                    out.append(process("Devanagari", "IAST", chunk))
                except Exception:
                    try:
                        from indic_transliteration import sanscript  # type: ignore
                        from indic_transliteration.sanscript import transliterate  # type: ignore
                        out.append(transliterate(chunk, sanscript.DEVANAGARI, sanscript.ITRANS))
                    except Exception:
                        out.append(chunk)
            else:
                out.append(_romanize_urdu_chunk(chunk))
            i = j
    return "".join(out)

def _romanize_urdu_chunk(text: str) -> str:
    m = {
        "ا":"a","آ":"aa","ب":"b","پ":"p","ت":"t","ٹ":"t","ث":"s","ج":"j","چ":"ch","ح":"h","خ":"kh",
        "د":"d","ڈ":"d","ذ":"z","ر":"r","ڑ":"r","ز":"z","ژ":"zh","س":"s","ش":"sh","ص":"s","ض":"z",
        "ط":"t","ظ":"z","ع":"a","غ":"gh","ف":"f","ق":"q","ک":"k","گ":"g","ل":"l","م":"m","ن":"n",
        "ں":"n","و":"o","ؤ":"o","ہ":"h","ھ":"h","ۃ":"h","ی":"i","ئ":"i","ے":"e","ؔ":"","ٰ":"","ٔ":"",
        "َ":"a","ِ":"i","ُ":"u","ْ":"","ٌ":"un","ٍ":"in","ً":"an","۔":".","،":",","؟":"?"
    }
    words = []
    w = []
    for ch in text:
        o = ord(ch)
        if (0x0600 <= o <= 0x06FF) or (0x0750 <= o <= 0x077F) or (0x08A0 <= o <= 0x08FF):
            w.append(ch)
        else:
            if w:
                words.append("".join(w))
                w = []
            words.append(ch)
    if w:
        words.append("".join(w))
    dict_map = {
        "کیسے":"kaise","کیسی":"kaisi","ہو":"ho","ہے":"hai","ہیں":"hain","نہیں":"nahi","میں":"mein","اور":"aur",
        "تم":"tum","آپ":"aap","کیا":"kya","کیوں":"kyun","صبح":"subah","رات":"raat","دن":"din","وقت":"waqt",
    }
    out = []
    for tok in words:
        if tok and all(((0x0600 <= ord(c) <= 0x06FF) or (0x0750 <= ord(c) <= 0x077F) or (0x08A0 <= ord(c) <= 0x08FF)) for c in tok):
            out.append(dict_map.get(tok, "".join(m.get(c, c) for c in tok)))
        else:
            out.append(tok)
    return "".join(out)

def to_urdu_script(text: str) -> str:
    if not text:
        return text
    def is_dev(ch: str):
        o = ord(ch)
        return 0x0900 <= o <= 0x097F
    out = []
    i = 0
    n = len(text)
    while i < n:
        if not is_dev(text[i]):
            out.append(text[i])
            i += 1
        else:
            j = i + 1
            while j < n and is_dev(text[j]):
                j += 1
            chunk = text[i:j]
            try:
                from aksharamukha.transliterate import process  # type: ignore
                out.append(process("Devanagari", "Urdu", chunk))
            except Exception:
                out.append(chunk)
            i = j
    return "".join(out)

def romanize_with_uroman(text: str) -> str:
    try:
        import uroman as ur
        u = ur.Uroman()
        # Detect script to choose correct ISO-639-3 code
        has_dev = contains_script(text, 0x0900, 0x097F)
        has_ar = contains_script(text, 0x0600, 0x06FF) or contains_script(text, 0x0750, 0x077F) or contains_script(text, 0x08A0, 0x08FF)
        lcode = "urd" if has_ar else ("hin" if has_dev else None)
        if lcode:
            return u.romanize_string(text, lcode=lcode)
        return u.romanize_string(text)
    except Exception:
        return text

def gemini_romanize_text(text: str, api_key: str | None, model: str | None = None) -> str:
    if not api_key or not text:
        return text
    m = model or "gemini-1.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
    prompt = (
        "Transliterate only Urdu/Hindi script to Roman Urdu using plain English letters. "
        "Leave English text unchanged. Preserve punctuation and newlines. Return only the transliterated text.\n" + text
    )
    try:
        data = {"contents": [{"parts": [{"text": prompt}]}]}
        r = requests.post(url, json=data, timeout=30)
        r.raise_for_status()
        js = r.json()
        return js.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", text) or text
    except Exception:
        return text


def pick_engine(preferred: str):
    """Return (engine_name, module) based on availability and preference."""
    if preferred in (None, "auto", "faster"):
        try:
            import faster_whisper  # type: ignore
            return "faster", faster_whisper
        except ImportError:
            if preferred == "faster":
                return None, None
    if preferred in (None, "auto", "openai"):
        try:
            import whisper  # type: ignore
            return "openai", whisper
        except ImportError:
            pass
    return None, None


def transcribe(engine: str, lib, file_path: Path, model_size: str, language: str | None, translate: bool, verbose: bool = False, on_segment=None, romanize: bool = False, to_urdu: bool = False, romanize_engine: str = "local", gemini_key: str | None = None, gemini_model: str | None = None):
    task = "translate" if translate else "transcribe"

    if engine == "faster":
        WhisperModel = lib.WhisperModel  # type: ignore
        model = WhisperModel(model_size, device="auto", compute_type="auto")
        if verbose:
            print("[info] Transcribing with faster-whisper...")
        segments_iter, info = model.transcribe(str(file_path), language=language, task=task, vad_filter=True)
        total = getattr(info, "duration", None)
        segments = []
        i = 0
        for s in segments_iter:
            i += 1
            t = (s.text or "").strip()
            if romanize and romanize_engine == "gemini" and t:
                t = gemini_romanize_text(t, gemini_key, gemini_model)
            elif romanize:
                t = romanize_text(t)
            elif to_urdu:
                t = to_urdu_script(t)
            segments.append({
                "start": s.start,
                "end": s.end,
                "text": t,
            })
            if on_segment:
                try:
                    on_segment(segments[-1], i, total)
                except Exception as e:
                    print(f"[warn] on_segment error: {e}")
            if verbose:
                if total and s.end:
                    pct = min(100.0, (s.end / total) * 100.0)
                    print(f"[progress] {pct:.1f}% ({s.end:.1f}s/{total:.1f}s)")
                else:
                    print(f"[progress] segment {i} @ {s.end or 0:.1f}s")
        if verbose:
            print("[info] Transcription complete.")
        return segments

    elif engine == "openai":
        model = lib.load_model(model_size)
        result = model.transcribe(str(file_path), language=language, task=task, fp16=False, verbose=verbose)
        segments = []
        i = 0
        for s in result.get("segments", []):
            i += 1
            t = (s.get("text") or "").strip()
            if romanize and romanize_engine == "gemini" and t:
                t = gemini_romanize_text(t, gemini_key, gemini_model)
            elif romanize:
                t = romanize_text(t)
            elif to_urdu:
                t = to_urdu_script(t)
            segments.append({
                "start": s.get("start"),
                "end": s.get("end"),
                "text": t,
            })
            if on_segment:
                try:
                    on_segment(segments[-1], i, result.get("duration"))
                except Exception as e:
                    print(f"[warn] on_segment error: {e}")
        return segments

    else:
        raise RuntimeError("No transcription engine available.")


def main():
    parser = argparse.ArgumentParser(description="Generate transcript (.txt and .srt) from a video/audio file.")
    parser.add_argument(
        "-i", "--input",
        default=r"d:\\Development\\Scripts\\video-to-audio\\audio.mp3",
        help="Path to the input video/audio file (e.g., MP4).",
    )
    parser.add_argument(
        "-m", "--model",
        default="small",
        help="Whisper model size (tiny, base, small, medium, large).",
    )
    parser.add_argument(
        "--language",
        default=None,
        help="Spoken language code (e.g., 'en'). If omitted, autodetect.",
    )
    parser.add_argument(
        "--translate",
        action="store_true",
        help="Translate to English instead of transcribing in the original language.",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "faster", "openai"],
        default="faster",
        help="Transcription engine to use.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print progress during transcription.",
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Write outputs incrementally during transcription.",
    )
    parser.add_argument(
        "--romanize",
        action="store_true",
        help="Convert Urdu/Hindi script to Roman Urdu (Latin).",
    )
    parser.add_argument(
        "--to-urdu",
        action="store_true",
        help="Convert Devanagari segments to Urdu script.",
    )
    parser.add_argument(
        "--romanize-only",
        action="store_true",
        help="Romanize existing outputs without re-transcribing.",
    )
    parser.add_argument(
        "--romanize-engine",
        choices=["local", "uroman", "gemini"],
        default="gemini",
        help="Engine for romanization.",
    )
    parser.add_argument(
        "--gemini-api-key",
        default=None,
        help="Gemini API key (or set GOOGLE_API_KEY env).",
    )
    parser.add_argument(
        "--gemini-model",
        default="gemini-2.5-flash",
        help="Gemini model name (e.g., gemini-2.5-flash).",
    )
    args = parser.parse_args()
    args.verbose = True
    args.stream = True
    args.translate = True
    args.romanize = True

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"[error] Input file not found: {input_path}")
        sys.exit(1)

    if shutil.which("ffmpeg") is None:
        print("[error] ffmpeg is not installed or not on PATH.")
        print("        Install options: \n"
              "          winget install Gyan.FFmpeg\n"
              "          choco install ffmpeg\n"
              "          or download from https://www.gyan.dev/ffmpeg/builds/ and add ffmpeg/bin to PATH")
        sys.exit(1)

    engine, lib = pick_engine(args.engine)
    if engine is None:
        print("[error] No transcription engine available.")
        print("        Install one of: \n"
              "          pip install faster-whisper\n"
              "          OR\n"
              "          pip install openai-whisper && pip install torch --index-url https://download.pytorch.org/whl/cpu")
        sys.exit(1)

    print(f"[info] Using engine: {engine}")
    print(f"[info] Model size: {args.model}")
    print(f"[info] Language: {'auto' if args.language is None else args.language}")
    print(f"[info] Task: {'translate' if args.translate else 'transcribe'}")
    print(f"[info] Input: {input_path}")

    base = input_path.with_suffix("")
    txt_path = Path(f"{base}.transcript.txt")
    srt_path = Path(f"{base}.srt")

    gemini_key = args.gemini_api_key or os.environ.get("GOOGLE_API_KEY")

    if args.romanize_only:
        if txt_path.exists():
            with txt_path.open("r", encoding="utf-8") as f:
                txt = f.read()
            if args.romanize and args.romanize_engine == "gemini" and txt:
                txt_r = gemini_romanize_text(txt, gemini_key, args.gemini_model)
            elif args.romanize and args.romanize_engine == "uroman" and txt:
                txt_r = romanize_with_uroman(txt)
            elif args.romanize:
                txt_r = romanize_text(txt)
            else:
                txt_r = txt
            with txt_path.open("w", encoding="utf-8") as f:
                f.write(txt_r)
        if srt_path.exists():
            out_lines = []
            with srt_path.open("r", encoding="utf-8") as f:
                for line in f:
                    ln = line.rstrip("\n")
                    if ln.strip().isdigit() or "-->" in ln:
                        out_lines.append(ln)
                    else:
                        if args.romanize and args.romanize_engine == "gemini" and ln:
                            out_lines.append(gemini_romanize_text(ln, gemini_key, args.gemini_model))
                        elif args.romanize and args.romanize_engine == "uroman" and ln:
                            out_lines.append(romanize_with_uroman(ln))
                        elif args.romanize:
                            out_lines.append(romanize_text(ln))
                        else:
                            out_lines.append(ln)
            with srt_path.open("w", encoding="utf-8") as f:
                f.write("\n".join(out_lines) + "\n")
        print(f"[done] Transcript saved: {txt_path}")
        print(f"[done] SRT saved: {srt_path}")
        return

    if args.stream:
        srt_file = srt_path.open("w", encoding="utf-8")
        txt_file = txt_path.open("w", encoding="utf-8")
        idx = {"i": 0}

        def on_segment(seg, i, total):
            idx["i"] = i
            start = format_timestamp(seg.get("start"))
            end = format_timestamp(seg.get("end"))
            text = (seg.get("text") or "").strip()
            if args.romanize and args.romanize_engine == "gemini" and text:
                text = gemini_romanize_text(text, gemini_key, args.gemini_model)
            elif args.romanize and args.romanize_engine == "uroman" and text:
                text = romanize_with_uroman(text)
            srt_file.write(f"{i}\n{start} --> {end}\n{text}\n\n")
            srt_file.flush()
            if text:
                if txt_file.tell() > 0:
                    txt_file.write(" ")
                txt_file.write(text)
                txt_file.flush()

        segments = transcribe(engine, lib, input_path, args.model, args.language, args.translate, args.verbose, on_segment, args.romanize, args.to_urdu, args.romanize_engine, gemini_key, args.gemini_model)
        txt_file.write("\n")
        txt_file.flush()
        srt_file.close()
        txt_file.close()
    else:
        segments = transcribe(engine, lib, input_path, args.model, args.language, args.translate, args.verbose, romanize=args.romanize, to_urdu=args.to_urdu, romanize_engine=args.romanize_engine, gemini_key=gemini_key, gemini_model=args.gemini_model)
        write_txt(segments, txt_path)
        write_srt(segments, srt_path)

    print(f"[done] Transcript saved: {txt_path}")
    print(f"[done] SRT saved: {srt_path}")


if __name__ == "__main__":
    main()
