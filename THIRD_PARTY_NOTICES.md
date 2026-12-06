# Third-party components

lyapa includes or uses the following open-source components. Their respective
licenses apply independently to the lyapa application code.

| Component | Version | License / source |
| --- | --- | --- |
| yandex-music-api | 3.2.3 | [LGPL-3.0](https://github.com/MarshalX/yandex-music-api) |
| yt-dlp | 2026.12.6 | [Unlicense and component licenses](https://github.com/yt-dlp/yt-dlp/blob/master/LICENSE) |
| CPython | build interpreter | [PSF License](https://docs.python.org/3/license.html) |
| PyInstaller | 6.22.3 | [GPL-2.0 with bootloader exception](https://pyinstaller.org/en/stable/license.html) |
| imageio-ffmpeg | 0.8.2 (build tool) | [BSD-2-Clause; FFmpeg binary has its own license](https://github.com/imageio/imageio-ffmpeg) |
| FFmpeg | bundled build, see `ffmpeg -version` | [FFmpeg licenses and source](https://ffmpeg.org/legal.html) |
| requests and its dependencies | pinned in `requirements-lock.txt` | [Requests](https://github.com/psf/requests) and upstream licenses |

FFmpeg is invoked as a separate executable. The bundled binary is obtained from
the published `imageio-ffmpeg==0.8.2` wheel, without modification except renaming.
The build script records its configuration and license in `assets/licenses/`.
FFmpeg source and build scripts are available from the wheel's upstream project:
https://github.com/imageio/imageio-ffmpeg/tree/v0.8.2/tools.
The arm64 binary's upstream is https://www.osxexperts.net/ (FFmpeg 9.0).
Exact URLs and SHA-256 are retained in `assets/licenses/ffmpeg-sources.json`.
FFmpeg source releases: https://ffmpeg.org/releases/.
Build configuration and the FFmpeg license notice are included alongside the
inventory. The GPL text is included as `assets/licenses/GPL-2.0.txt`.

Dependency license texts and notices are retained in the bundled Python packages
where provided. A generated inventory is included in `assets/licenses/python-packages.txt`.
