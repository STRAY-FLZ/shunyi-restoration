"""从本地 07:40 母版导出带有公开章节的无声步行影片。"""
import argparse
import csv
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import av
import imageio_ffmpeg

# E 阶段 720p 母版的后期调整。F 阶段调色完成的输入直接跳过。
GRADE = (
    "scale=iw:ih:in_color_matrix=bt601:in_range=tv:flags=accurate_rnd+full_chroma_int,format=gbrp16le,"
    "curves=master=0/0.007 0.12/0.132 0.38/0.388 0.65/0.653 0.88/0.873 1/0.987:"
    "r=0/0 0.54/0.544 1/1:b=0/0.004 0.54/0.538 1/0.994,"
    "scale=1920:1080:flags=spline+accurate_rnd+full_chroma_int:out_color_matrix=bt709:out_range=tv,"
    "format=yuv420p,unsharp=5:5:0.14:5:5:0,fade=t=in:s=0:n=31,fade=t=out:s=11453:n=46,"
)


def check(path, chapters):
    with av.open(str(path)) as film:
        assert len(film.streams.video) == 1 and not film.streams.audio
        assert all(s.type in {"video", "data"} for s in film.streams)
        video = film.streams.video[0]
        assert video.average_rate == 25 and video.duration * video.time_base == 460
        assert (video.codec_context.width, video.codec_context.height) == (1280, 720)
        assert len(film.chapters()) == len(chapters) == 15
        for ch, row in zip(film.chapters(), chapters):
            assert ch["metadata"]["title"] == row["章节"]
            assert ch["start"] == 1000 * int(row["起始秒"])
        video.codec_context.thread_type = "AUTO"
        keys = set()
        for i, frame in enumerate(film.decode(video)):
            assert not frame.is_corrupt and frame.pts * frame.time_base * 25 == i
            if frame.key_frame:
                keys.add(i)
        assert i == 11499 and all(int(row["起始秒"]) * 25 in keys for row in chapters)
    print("通过检查，11,500 帧，15 章，无音轨。")


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path)
    args.add_argument("--stage-e", action="store_true", help="输入为未调色的 E 阶段母版")
    args.add_argument("--check", action="store_true", help="只检查已下载的公开版")
    options = args.parse_args()
    with Path(__file__).with_name("chapters.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if options.check:
        return check(options.source, rows)
    output = Path("shunyi-2026.mp4")
    if output.exists():
        raise FileExistsError(output)
    meta = [";FFMETADATA1", "title=再见旗杆 · 顺德一中 2026 · 无声公开版"]
    starts = [int(row["起始秒"]) for row in rows] + [460]
    for i, row in enumerate(rows):
        meta.extend(["[CHAPTER]", "TIMEBASE=1/1000", f"START={1000*starts[i]}",
                     f"END={1000*starts[i+1]}", "title=" + row["章节"]])
    filters = (GRADE if options.stage_e else "") + "scale=1280:720:flags=lanczos"
    with TemporaryDirectory(dir=output.parent) as folder:
        data = Path(folder) / "chapters.txt"
        movie = Path(folder) / output.name
        data.write_text("\n".join(meta) + "\n", encoding="utf8")
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-i", str(options.source),
                        "-f", "ffmetadata", "-i", str(data), "-map", "0:v:0", "-an", "-sn",
                        "-map_metadata", "1", "-map_chapters", "1", "-vf", filters,
                        "-c:v", "libx264", "-crf", "22", "-preset", "fast", "-threads", "10",
                        "-g", "75", "-force_key_frames", "chapters", "-pix_fmt", "yuv420p",
                        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                        "-movflags", "+faststart", str(movie)], check=True)
        check(movie, rows)
        movie.rename(output)


if __name__ == "__main__":
    main()
