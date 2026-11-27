#!/usr/bin/env bash
# Live BTC chart stream loop — GitHub Actions runner version.
# Env:
#   YT_STREAM_KEY  (GitHub Actions secret; never commit a real key)
#   DURATION_SEC   (default 3600; 0 = until stopped)
#   RTMP_URL       (default rtmps://a.rtmp.youtube.com/live2)
# The frame is re-rendered every 10s; ffmpeg -loop 1 re-reads the file each
# frame, so the stream chart stays live. Audio: Screen Saver music bed loop
# (CC-BY 3.0, Kevin MacLeod — see README.md for attribution).
# ffmpeg's stderr is saved to ffmpeg.log next to this script.
set -euo pipefail
cd "$(dirname "$0")"
: "${YT_STREAM_KEY:?set YT_STREAM_KEY}"
RTMP_URL="${RTMP_URL:-rtmps://a.rtmp.youtube.com/live2}"
DURATION_SEC="${DURATION_SEC:-3600}"

# First frame now, then refresh in background every 10s.
python3 render_chart.py live-frame.png
( while true; do sleep 10; python3 render_chart.py live-frame.png || true; done ) &
REFRESH_PID=$!
trap 'kill $REFRESH_PID 2>/dev/null; exit 0' INT TERM

FFMPEG_ARGS=(
  -loop 1 -framerate 1 -i live-frame.png
)
# Audio is optional: the workflow downloads the music bed at runtime;
# if the file is missing the stream is video-only instead of failing.
if [ -f music/screen-saver.mp3 ]; then
  FFMPEG_ARGS+=(-stream_loop -1 -i music/screen-saver.mp3 -c:a aac -b:a 128k)
fi
FFMPEG_ARGS+=(
  -c:v libx264 -pix_fmt yuv420p -r 30 -g 60 -preset veryfast -b:v 4500k -maxrate 4500k -bufsize 9000k
  -shortest
  -f flv "${RTMP_URL}/${YT_STREAM_KEY}"
)
if [ "$DURATION_SEC" != "0" ]; then
  timeout "$DURATION_SEC" ffmpeg "${FFMPEG_ARGS[@]}" 2> ffmpeg.log || true
else
  ffmpeg "${FFMPEG_ARGS[@]}" 2> ffmpeg.log || true
fi
kill $REFRESH_PID 2>/dev/null || true
echo "stream ended"
