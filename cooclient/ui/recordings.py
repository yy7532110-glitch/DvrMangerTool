"""Local replay data. DVR timestamps encode device wall time as UTC."""

import calendar
import datetime as dt
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .. import diskread
from ..network_replay import NetworkSource
from ..ffmpeg_locate import find_ffprobe
from ..platform_util import hidden_subprocess_kwargs


def wall(ts, fmt="%H:%M:%S"):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime(fmt)


def duration(seconds):
    h, rem = divmod(max(0, int(seconds)), 3600)
    return f"{h:02}:{rem // 60:02}:{rem % 60:02}"


@dataclass(frozen=True)
class Clip:
    name: str
    start: int
    end: int
    channel: int
    size: int
    part: int = -1
    record: diskread.Record | None = None
    path: Path | None = None
    alarm: str = ""
    manual: bool = False
    remote: NetworkSource | None = None

    def matches(self, keyword):
        if not keyword:
            return True
        fields = f"{self.name} CH{self.channel} {wall(self.start)} {wall(self.end)} {self.kind} {self.alarm}"
        return keyword in fields.casefold()

    @property
    def bad(self):
        return bool(self.record and self.record.record_type)

    @property
    def kind(self):
        return "报警" if self.alarm else "手动" if self.manual else "普通"

    @property
    def length(self):
        return self.end - self.start

    @classmethod
    def disk(cls, part, record):
        r = record
        ch = r.chn + 1
        name = f"CH{ch}_{wall(r.start_time, '%Y%m%d_%H%M%S')}_P{part}_{r.record_id}.mp4"
        return cls(
            name,
            r.start_time,
            r.end_time,
            ch,
            r.size_bytes_est,
            part,
            r,
            alarm=diskread.format_alarm_type(r.alarm_type) if r.alarm_type else "",
        )


@dataclass
class Group:
    start: int
    end: int
    clips: list[Clip]

    @property
    def length(self):
        return self.end - self.start


def query_groups(rows, start, channel):
    """在线和本地检索均以时段首条录像为基准，组内按通道、时间排列。"""
    group = []
    for row in sorted(rows, key=start):
        # Short consecutive files from the same camera are separate time slots.
        if group and (start(row) - start(group[0]) > 60 or any(
                channel(c) == channel(row) and c.end <= start(row) for c in group)):
            yield sorted(group, key=channel)
            group = []
        group.append(row)
    if group:
        yield sorted(group, key=channel)


def group_rows(clips, *, playback=False):
    if not playback:
        return [
            Group(min(c.start for c in rows), max(c.end for c in rows), rows)
            for rows in query_groups(clips, lambda c: c.start, lambda c: c.channel)
        ]
    # 同步播放只合并具有公共交集的片段。
    groups = []
    for c in sorted(clips, key=lambda c: (c.start, c.channel)):
        g = groups[-1] if groups else None
        if g and c.start < g.end and all(x.channel != c.channel for x in g.clips):
            g.clips.append(c)
            g.start = c.start
            g.end = min(g.end, c.end)
        else:
            groups.append(Group(c.start, c.end, [c]))
    for g in groups:
        g.clips.sort(key=lambda c: c.channel)
    return groups


def probe(path):
    exe = find_ffprobe()
    if not exe:
        raise RuntimeError("未找到 ffprobe，无法读取录像信息")
    result = subprocess.run(
        [
            exe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_type:format=duration:format_tags=creation_time",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        timeout=12,
        **hidden_subprocess_kwargs(),
    )
    data = json.loads(result.stdout)
    if not data.get("streams"):
        return None
    info = data["format"]
    length = max(1, round(float(info["duration"])))
    stat = path.stat()
    stamp = dt.datetime.fromtimestamp(stat.st_mtime) - dt.timedelta(seconds=length)
    tag = info.get("tags", {}).get("creation_time")
    if tag:
        try:
            stamp = dt.datetime.fromisoformat(tag.replace("Z", "+00:00")).astimezone()
        except ValueError:
            pass
    match = re.search(
        r"((?:19|20)\d{2}[-_]?\d\d[-_]?\d\d)[_ T-]?(\d\d[:_-]?\d\d[:_-]?\d\d)", path.stem
    )
    if match:
        try:
            stamp = dt.datetime.strptime(re.sub(r"\D", "", match[0]), "%Y%m%d%H%M%S")
        except ValueError:
            pass
    start = calendar.timegm(stamp.timetuple())
    ch = re.search(r"(?:ch(?:annel)?|通道)[_ -]?(\d{1,2})", path.stem, re.I)
    alarm = next((x for x in ("急刹", "碰撞", "超速", "报警") if x in path.stem), "")
    return Clip(
        path.name,
        start,
        start + length,
        int(ch[1]) if ch else 1,
        stat.st_size,
        path=path,
        alarm=alarm,
        manual="手动" in path.stem,
    )


def read_folder(folder, cancel):
    for p in sorted(Path(folder).iterdir()):
        if cancel.is_set():
            return
        if p.suffix.lower() in (".avi", ".mp4") and p.is_file():
            try:
                clip = probe(p)
            except (ValueError, KeyError, OSError, subprocess.TimeoutExpired):
                continue
            if clip:
                yield clip
