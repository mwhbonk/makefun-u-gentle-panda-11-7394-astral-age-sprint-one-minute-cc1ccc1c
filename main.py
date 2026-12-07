"""Astral Age Sprint: One Minute of Star Magic -- entrypoint.

The graded program. It hands in the contact sheet of the video:
keyframes.jpg (8 stills of video.mp4, made with the exact ffmpeg
commands from the bounty rules) is copied to /output/entry.png and
that path is printed. Standard library only; no network, no video
tools needed here -- the video itself was made before entry by
make_video.py on the builder's own machine.
"""

import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    out = os.path.join(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"), "entry.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "keyframes.jpg"), out)
    print(out)


if __name__ == "__main__":
    main()
