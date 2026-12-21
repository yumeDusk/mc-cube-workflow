import argparse
import subprocess
from pathlib import Path

from PIL import Image


def frame(prefix, index, views):
    strip = Image.new("RGB", (512 * views, 512), "#20232b")
    for column in range(views):
        with Image.open(f"{prefix}-{index}-{column}.png") as source:
            if source.size != (512, 512):
                raise ValueError("Unexpected panel size")
            panel = source.convert("RGBA")
            strip.paste(panel, (512 * column, 0), panel)
    return strip


def render(args, pipe):
    frames = []
    for i in range(args.count):
        strip = frame(args.prefix, i, args.views)
        if pipe:
            pipe.write(strip.tobytes())
        frames.append(strip.resize((320 * args.views, 320), Image.Resampling.LANCZOS))
    samples = frames[::max(1, len(frames) // 10)]
    colors = Image.new("RGB", (frames[0].width, len(samples) * 320))
    for i, sample in enumerate(samples):
        colors.paste(sample, (0, 320 * i))
    table = colors.quantize(256)
    sequence = [f.quantize(palette=table, dither=Image.Dither.NONE) for f in frames]
    options = {"loop": 0} if args.loop else {}
    ticks = [round(i * args.duration * 100 / args.count) for i in range(args.count + 1)]
    delays = [10 * (b - a) for a, b in zip(ticks, ticks[1:])]
    with open(args.prefix + ".gif", "xb") as stream:
        sequence[0].save(stream, format="GIF", save_all=True, append_images=sequence[1:],
                         duration=delays, optimize=False, disposal=1, **options)
    with Image.open(args.prefix + ".gif") as gif:
        if gif.info.get("loop") != options.get("loop") or gif.size != frames[0].size:
            raise ValueError("GIF playback mismatch")
        duration = 0
        for i in range(gif.n_frames):
            gif.seek(i)
            gif.load()
            duration += gif.info["duration"]
        if duration != sum(delays):
            raise ValueError("GIF duration mismatch")
        print(gif.n_frames)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("prefix")
    parser.add_argument("count", type=int)
    parser.add_argument("views", type=int, choices=[2, 3])
    parser.add_argument("duration", type=float)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    if not 2 <= args.count <= 300 or not 0.02 * args.count <= args.duration <= 61:
        raise ValueError("Invalid preview duration")
    if not args.ffmpeg:
        render(args, None)
        return
    output = args.prefix + ".mp4"
    command = [args.ffmpeg, "-loglevel", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{512 * args.views}x512", "-r", str(args.count / args.duration), "-i", "pipe:0",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "15", "-movflags", "+faststart", output]
    with subprocess.Popen(command, stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as encoder:
        try:
            render(args, encoder.stdin)
            encoder.stdin.close()
            if encoder.wait(timeout=60):
                raise ValueError("Video encoding failed")
        except BaseException:
            encoder.kill()
            raise
    with open(output, "rb") as stream:
        if stream.read(8)[4:] != b"ftyp":
            raise ValueError("Invalid MP4 header")


if __name__ == "__main__":
    main()
