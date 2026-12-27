# P1S print guard

Watches a Bambu Lab P1S through its own chamber camera and tells your phone when a print goes wrong. A vision
model on your own Mac looks at a photo every minute and says in plain words what it sees. If two photos in a row
look like a failure, you get an alert with the photo. No extra camera, no account, and by default no cloud AI.

**Experimental.** In test photos it spots tangled "spaghetti" well and most photos of a print that snapped
([test results](#how-well-it-works)). On a live printer it has missed the one failure it met so
far. It now spots that one in the saved photos, but it has not caught a failure live yet, so keep checking your prints.

![The web page: the latest photo, the AI's answer and the print's progress](docs/web-page.png)

```
P1S camera --photo--> guard.py on the Mac --> vision model (Ollama, or Claude / OpenAI / Gemini)
                          |
                          +--> phone and Mac alert, and pause (optional)
```

It also warns you when it can't do its job: camera not answering or frozen, picture too dark, AI not answering.

## What you need

- A Bambu Lab P1S on the same network. Only a P1S has been tested.
- A Mac that stays on during prints. The guard and page are plain Python and Node, but `start.sh`, the desktop banner
  and staying awake use macOS commands.
- [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org) 22 or newer, and [Ollama](https://ollama.com) with
  the default model (developed on an M4 Max, about 15 to 30 seconds a check):

```bash
ollama pull gemma4:12b
```

## Set up

The settings are in `config.toml`, which git ignores. Create it with `cp config.example.toml config.toml`.

1. **Printer.** Put the P1S's IP address, access code and serial number under `[printer]`. The IP address and code
   are on the printer's screen under Settings > WLAN. The serial number is on the printer's Settings > Device page
   or in Bambu Studio. To type the code in without showing it: `uv run python guard.py set-code`.
2. **Phone.** Install the free **ntfy** app and subscribe to a topic with a long random name
   (`uuidgen` makes one), then put that name in `ntfy_topic`. Alerts and photos pass
   through ntfy.sh, and anyone who knows the topic can see them. You can use your own ntfy server instead.
3. **Light.** Keep the chamber light on during prints.

Check the phone alert, then the camera and the AI:

```bash
uv run python guard.py test-alert
```

```bash
uv run python guard.py snap
```

Then start the guard and its web page (the first start takes a little longer, because it builds the page):

```bash
./start.sh
```

It prints the page's address. Ctrl+C stops both. The Mac has to stay awake while it watches; `start.sh` handles that
unless you close the lid. To run the guard without the page: `caffeinate -i uv run python guard.py run`.

The printer serves its camera to two viewers at a time. If the guard says the camera is not answering, close
other programs that show it, such as Home Assistant.

## The web page

A Next.js app in `web/`, open to any device on your home Wi-Fi at the address `start.sh` prints. It shows the latest
photo, the AI's answer and the print's progress, lets you go back through past checks, and changes the main settings.
Settings changed there are kept in `state/settings.json` and win over `config.toml`.

Your answers ("That's right", "False alarm", "Missed a problem") are saved with their photos in `feedback/`, to test
and tune the AI later. They don't change how it judges by themselves.

There is no login: anyone on your Wi-Fi can open the page, see the photos and change those settings. It never reads
the access code. Don't forward its port to the internet; to use it away from home, use a private VPN such as Tailscale
and open the Mac by its IP address.

The guard and the page only share files: `state/` (status, settings, photo requests), `history/` and `feedback/`.

| API | What it does |
|---|---|
| `GET /api/status` | What the guard and printer are doing |
| `GET /api/checks` | The last 60 checks, plus problems and answered checks |
| `GET /api/photos/<id>` | One photo |
| `PUT`, `DELETE /api/checks/<id>/feedback` | Save or take back your answer |
| `PUT /api/settings` | Change the settings |
| `POST /api/check-now` | Take a photo now |

## Choosing the AI

| `provider` | Default model | Photos leave your network | Needs |
|---|---|---|---|
| `ollama` | `gemma4:12b` | no | Ollama running on this Mac |
| `anthropic` | `claude-opus-5-6` | yes | `ANTHROPIC_API_KEY` |
| `openai` | `gpt-6-luna` | yes | `OPENAI_API_KEY` |
| `google` | `gemini-3.8-flash` | yes | `GEMINI_API_KEY` |

For the cloud ones, run `uv sync --extra anthropic` (or `openai`, `google`) first. At one photo a minute,
`claude-haiku-5-5` is far cheaper than Opus; set it with `model`.

Don't use `gemma4:e2b`: it called an empty bed a normal print.

### How well it works

One photo at a time with the default local model, December 2026. Each photo was marked good or failed before
the test.

| Photos | Judged right |
|---|---|
| Spaghetti on other printers | 36 of 36 |
| Spaghetti, same Bambu camera view | 19 of 20 |
| Tall print snapped, same Bambu camera view | 12 of 16 |
| Good prints on other printers, no false alarm | 21 of 21 |
| Good prints, same Bambu camera view, no false alarm | 34 of 34 |

The Bambu failures come from just two prints, and many photos are frames of the same print, so expect different
numbers on yours. Seven of the 16 snapped photos were used to tune the close-up below; of the nine kept aside, it
caught seven.

For the built-in camera, a local model looks several times: at the whole photo, then at a brightened close-up under
the print head, then at three close-ups of the bed at nozzle height. Without the close-up under the head it caught
only 2 of the 16 snapped photos, because it missed the filament hanging in the air. The close-up also took scratches
on the bed and the shiny edge of a low part for hanging filament, so that answer is ignored while the bed is right
below the head. That rule was added after seeing those false alarms. With it, about 80 photos sampled from two prints
on a live P1S gave none.

It then sent one false alarm on the last layer of a good print: the head was so far to the left that the close-up
missed it, and a curved part with tree supports looked like a hanging ribbon. Hanging filament now has to pass a second
question, asked with a wider picture that always shows the head. That clears all three photos it got wrong on that
print, and still confirms all eight snapped photos where the close-up saw hanging filament. The question was written
with those same photos. It is not reliable alone: asked about 14 other good photos of that print, it saw hanging
plastic in three. So it is only asked when the close-up saw some too.

The bed close-ups come from a real miss: a small first layer tore up behind a finished part, and the guard called
three photos of it fine. It now flags all three, but they are also the photos it was tuned on. Supports and first
outlines sometimes looked torn too, so a torn layer has to pass a second question. With that, 60 other photos from the
same two prints gave no false alarm.

The photos are from two public sets, [Masamsa/3d-print-failure-detection](https://huggingface.co/datasets/Masamsa/3d-print-failure-detection)
and [Javiai/failures-3D-print](https://huggingface.co/datasets/Javiai/failures-3D-print). They are not included here
because neither set states a license.

What helped most on the first look was making the model list everything on the bed, and any loose plastic, before it
judges. The photo is also enlarged first, because small models miss small, far-away parts.

## Pausing (optional)

With the serial number filled in, the guard sleeps between prints and tells you when the printer pauses or fails by
itself. If no status arrives, it just watches all the time.

`auto_pause = true` pauses the printer after a confirmed failure. Recent P1S firmware only takes commands from other
programs in **LAN-only mode with Developer Mode on**, which cuts off Bambu's cloud and the Handy app away from home.
Without it, leave `auto_pause` off and stop the print from Handy when the alert arrives. If the printer ignores a
pause, you get a second alert telling you to stop it yourself.

The guard does not check the printer's certificate, so use it only on a network you trust.

## Tuning

Every photo and answer is saved in `history/` (last 500). To try a photo again after a change:

```bash
uv run python guard.py check history/PHOTO.jpg
```

Too many false alarms: raise `min_confidence` or `bad_checks_needed`. Missed failures: lower them, move the
camera closer, or use a stronger model. Leave `auto_pause` off until it has watched a few prints without
false alarms.

This is a helper, not a safety device. It will miss some failures and does not detect fire or smoke.

## Using an ESP32 camera instead

Only needed if the built-in camera's view is not good enough. Set `url` under `[camera]` to the board's address.

### Flash it

Copy `firmware/p1s_cam/secrets.h.example` to `secrets.h` in the same folder and put your Wi-Fi in it
(2.4 GHz only). Plug the board in, find its port with `arduino-cli board list`, then use the line for your board:

| Board | `--fqbn` |
|---|---|
| ESP32-CAM (AI Thinker) | `esp32:esp32:esp32cam` |
| Seeed XIAO ESP32S3 Sense | `esp32:esp32:XIAO_ESP32S3:PSRAM=opi` |
| Generic ESP32-S3 CAM | `esp32:esp32:esp32s3:PSRAM=opi,PartitionScheme=huge_app` |

```bash
arduino-cli compile --upload --fqbn esp32:esp32:esp32cam -p /dev/cu.usbserial-XXXX firmware/p1s_cam
```

The firmware compiles for these boards but has not been used with the guard on a real printer yet. For an ESP32-CAM
on a USB base, seat the camera board on the base before plugging it in. If the upload can't connect, hold the
base's IO0 button while it says "Connecting...". Afterwards press RST once.

If you flash more than one board, give each its own `CAM_NAME` in `secrets.h`.

Open `http://p1s-cam.local/capture` to see a photo. If that name does not work, use the
IP address from the serial monitor (115200 baud).

Other boards: pick the camera model in `firmware/p1s_cam/board_config.h`.

### Mount it

- Aim it at the whole bed and the nozzle, from a front corner. Avoid glare from the door.
- Leave the chamber light on during prints. The guard says so if the picture is black.
- Outside the glass is safest for the board. The closed chamber gets hot with ABS or ASA, and a PLA mount will sag.
- Use a good 5 V supply (1 A or more). Weak power is the usual cause of random restarts.

## Tests

```bash
uv run --all-extras pytest
```

Without `--all-extras`, the three cloud AI tests are skipped.

```bash
cd web && npm install && npm test
```

## Similar projects

- [obico-bambu](https://github.com/Fexiven/obico-bambu) and
  [ha-bambu-lab-p1-spaghetti-detection](https://github.com/nberktumer/ha-bambu-lab-p1-spaghetti-detection) use
  Obico's model, which is trained to spot failed prints.
- [3d-print-monitor](https://github.com/kdmukAI-bot/3d-print-monitor) compares the photo with what the G-code says should be there.

## License

[MIT](LICENSE), except `firmware/p1s_cam/camera_pins.h`, which comes from Espressif's
[arduino-esp32](https://github.com/espressif/arduino-esp32) under LGPL-2.1.

Not affiliated with or endorsed by Bambu Lab.
