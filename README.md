# wizlamp-gui

A small web interface for controlling WiZ lamps over your local network. One Python
file and one HTML page, no dependencies outside the standard library, no cloud account
needed for the controls it offers.

> **Unofficial.** This project is not affiliated with, endorsed by or supported by WiZ
> or Signify. "WiZ" is their trademark. Use it only with lamps you own or have
> permission to control.

The interface is in Turkish.

## Features

- Find lamps on the local network and control one or several at once
- On/off, brightness, colour temperature, RGB colour, cold and warm white channels
- The lamp's favourites and built-in scenes, with speed for dynamic scenes
- Schedules by time and weekday, run by the server (no cloud needed)
- Device information (module, firmware, signal strength, configuration)
- Token protected, usable from a phone

Not available, because they need the official app and its cloud account: remote
control through WiZ servers, music sync, camera features, firmware updates and
changing the lamp's configuration.

## Requirements

- Linux with Python 3 (developed on 3.13) and the `ip` command
- WiZ lamps on the same local network as the machine running the server
- Tested with module `ESP25_SHRGB_01`, firmware 1.38.0. Other models and firmware
  versions may behave differently.

## Run

```bash
git clone https://github.com/MmuradC/wizlamp-gui.git
```

```bash
cd wizlamp-gui
```

```bash
python3 wizlamp.py
```

The server prints the addresses it listens on and an access token. Open
`http://127.0.0.1:8099/?t=<token>`.

## Configuration

All settings are optional environment variables.

| Variable | Default | Meaning |
| --- | --- | --- |
| `WIZ_PORT` | `8099` | HTTP port |
| `WIZ_BIND` | `127.0.0.1`, plus the `tailscale0` address if there is one | Comma separated addresses to listen on |
| `WIZ_IPS` | *(empty)* | Comma separated lamp addresses. When set, only these are scanned |
| `WIZ_SUBNET` | detected | Network prefix to scan, with the trailing dot, e.g. `192.168.1.` |
| `WIZ_TOKEN` | generated | Access token |

Without `WIZ_IPS`, addresses `.1` to `.254` of the detected network are scanned and
every lamp that answers is listed. On a shared network, set `WIZ_IPS` to your own lamps.

The token, lamp names and schedules are stored in `~/.config/wizlamp/`. Schedules use
the server's local time.

## Run as a service

`~/.config/systemd/user/wizlamp.service`, assuming the repository is in
`~/wizlamp-gui`:

```ini
[Unit]
Description=WiZ lamp web UI
After=network-online.target

[Service]
Type=simple
WorkingDirectory=%h/wizlamp-gui
ExecStart=/usr/bin/python3 %h/wizlamp-gui/wizlamp.py
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
```

```bash
systemctl --user enable --now wizlamp
```

To keep it running while you are logged out:

```bash
loginctl enable-linger "$USER"
```

## Remote access

The server speaks plain HTTP. Do not expose it to the internet. To reach it from your
own devices over https, one option is Tailscale (tailnet only):

```bash
tailscale serve --bg --https=10000 http://127.0.0.1:8099
```

The access token appears in the server's log, both at startup and in the request line
when a page is opened with `?t=`. Treat the log accordingly. To change the token,
delete `~/.config/wizlamp/token` and restart.

## Protocol notes

Lamps answer JSON requests on UDP port 38899. On the tested firmware:

| Method | Behaviour |
| --- | --- |
| `getPilot`, `getSystemConfig`, `getModelConfig`, `getUserConfig`, `getFavs`, `getPower`, `getTime` | Answered |
| `setPilot` | Accepted |
| `setUserConfig`, `setSystemConfig`, `setFavs` | Rejected with `-32600`; the firmware expects signed messages. This project does not sign messages |

While a lamp is off it ignores `dimming` and `sceneId` unless the same message also
carries `state`, so the app always sends the current state along.

The local interface has no authentication: anyone on the same network can control the
lamps. Putting them on a separate IoT network is a sensible precaution. A firmware
update could also start requiring signatures for `setPilot` and break local control.

## License

GNU General Public License v3.0, see [LICENSE](LICENSE).
