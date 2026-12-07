import sys
import argparse
import numpy as np
import soundfile as sf
from kokoro import KPipeline

def main():
    for stream in (sys.stdin, sys.stderr):          # Windows defaults to a legacy code page; narration is UTF-8
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Kokoro TTS Wrapper for Chizzify")
    parser.add_argument("--output_file", required=True, help="Output WAV file path")
    parser.add_argument("--voice", default="am_liam", help="Voice model name (default: am_liam)")
    parser.add_argument("--lang_code", default="a", help="Language code ('a' for US English, 'b' for UK English)")
    parser.add_argument("--speed", type=float, default=1.0, help="Speech rate multiplier")
    
    # Safely parse known arguments and ignore flags like --model passed by pipeline.py
    args, unknown = parser.parse_known_args()

    # Read narration text from stdin
    text = sys.stdin.read().strip()
    if not text:
        sys.stderr.write("Error: No text provided to Kokoro TTS.\n")
        sys.exit(1)

    # Initialize Kokoro pipeline
    pipeline = KPipeline(lang_code=args.lang_code)

    # Generate speech
    generator = pipeline(text, voice=args.voice, speed=args.speed)

    audio_chunks = []
    for _, _, audio in generator:
        if audio is not None:
            audio_chunks.append(audio)

    if not audio_chunks:
        sys.stderr.write("Error: Audio generation failed.\n")
        sys.exit(1)

    # Combine numpy chunks and save as 24kHz WAV
    full_audio = np.concatenate(audio_chunks)
    sf.write(args.output_file, full_audio, 24000)

if __name__ == "__main__":
    main()
