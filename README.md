# muse-academy-live

Live BTC chart stream for the Muse Academy YouTube channel, streamed from a
GitHub Actions runner. The runner has open internet, so it can push RTMP to
YouTube's ingest — the machine that renders the chart locally cannot, because
its network proxy only allows regular web traffic.

## How it works

- `render_chart.py` draws one 1920x1080 frame (Kraken 15m + 1m candles,
  MA20, RSI, block height, fee, Fear & Greed). Price is always the close of
  the last Kraken 15m candle, so price and candles always agree.
- `stream_loop.sh` re-renders the frame every 10 seconds and streams it with
  ffmpeg (libx264 + AAC) to `rtmps://a.rtmp.youtube.com/live2/<key>`, with the
  Screen Saver music bed looping underneath. The music file is downloaded at
  runtime from incompetech (it is not committed to the repo); if the download
  fails the stream continues video-only.
- `.github/workflows/live.yml` runs it on `ubuntu-latest`.

## Running a live

1. In YouTube Studio, open the Live Control Room for the stream and copy the
   stream key.
2. In this repo: Settings > Secrets and variables > Actions > New repository
   secret. Name: `YT_STREAM_KEY`. Value: the stream key from step 1.
3. Actions tab > "Live BTC chart" > Run workflow. Choose `mode: live` and a
   duration in seconds (3600 = 1 hour). Run workflow.
4. The broadcast goes live in Studio once the runner connects. Watch it at
   the stream's watch URL.

To verify the relay path without the real key, run with `mode: test` first:
it streams for 30 seconds with a dummy key and prints whether ffmpeg opened
the RTMP output (`RESULT: RTMP egress WORKS`).

## Music attribution

Background music: "Screen Saver" by Kevin MacLeod (incompetech.com),
licensed under Creative Commons: By Attribution 3.0.
The same credit is in every Muse Academy video description.

## Security

- The stream key lives only as a GitHub Actions secret. Never commit a key,
  token, or credential to this repo.
- The chart uses only public APIs (Kraken, CoinGecko, alternative.me,
  mempool.space). No keys needed.
