# <img src="docs/icon.png" width="40" align="center"> V-Steer

Steer in Zwift or MyWhoosh with a ThinkRider VS200 thumb remote. Tap `+` to move right and
`−` to move left.
Your other VS200 keeps shifting through the trainer as before.

## You need

- A Windows 10/11 PC with Bluetooth.
- A second VS200 that is **not** connected to the trainer.
- Zwift on this PC or another device on the same network, or MyWhoosh on this PC.

## First run

1. Download `V-Steer.exe` from [Releases](https://github.com/valeraparafin/v-steer/releases/latest).
2. Run it. If Windows says it protected your PC, click **More info → Run anyway**.
   V-Steer has no window: its icon appears next to the clock (behind `^` if hidden).
3. If Windows Firewall asks, click **Allow** (Private networks is enough).
4. A notification asks you to press a button on the VS200: wake the steering remote and press
   any button. The app remembers this remote.
5. For Zwift, open **Paired Devices → Controls** and pick **KICKR BIKE PRO 1337**.
   Zwift says "Welcome to steering". For MyWhoosh, open the game on the same PC and keep it in focus.
   For background steering, see [Direct MyWhoosh steering](#direct-mywhoosh-steering-experimental).

   <img src="docs/screens/zwift-pair.png" width="400" alt="Zwift's Pair Device list with KICKR BIKE PRO 1337 ticked">

6. Ride: `+` moves you one step right, `−` one step left.

To stop, right-click the icon → **Quit**.

## Every next ride

Run `V-Steer.exe` (or tick **Start with Windows** in its menu), then start your game.

- V-Steer started while Zwift is already open: Zwift pairs it by itself.
- V-Steer started first (e.g. with Windows): in Zwift, **Paired Devices → Controls** → pick
  **KICKR BIKE PRO 1337** once per ride; it is listed at once. Zwift restores only Bluetooth
  devices by itself, not Wi-Fi ones like this ([#10](https://github.com/valeraparafin/v-steer/issues/10)).

V-Steer automatically gives a ready Zwift Controls connection priority. MyWhoosh receives `←` and
`→` when its window has keyboard focus and the Zwift link is still waiting. Close the tray menu and
click the game window to return focus to MyWhoosh.

After 10 minutes without a game connection or a focused MyWhoosh window, V-Steer lets the
remote sleep to save its battery. Press a button to wake it and reconnect.

### Direct MyWhoosh steering (experimental)

To steer while another window has focus, run MyWhoosh and V-Steer on the same Windows PC.

1. In the tray menu, choose **Open settings folder** and open `config.toml`.
2. Set `direct = true` in the existing `[mywhoosh]` section. If the section is missing, add these lines at the end.

   ```toml
   [mywhoosh]
   direct = true
   ```

3. Quit and restart V-Steer. In MyWhoosh, open **Device Connection**, click the handlebar icon
   next to **BLE** and choose **Yes**. The blue icon confirms the connection.
4. Start riding and switch to another window. Each tap sends one steering command.
   **Open log** shows `MyWhoosh over OpenBikeControl` for direct steering.

Zwift Controls keeps priority. When the direct link disconnects, focus MyWhoosh to use arrow-key steering.
To disable direct steering, set `direct = false` and restart V-Steer.

## The tray icon

| icon | means |
|------|-------|
| <img src="docs/tray/ready.png" width="24"> | remote connected and a game selected |
| <img src="docs/tray/partial.png" width="24"> | waiting for the remote or a game |
| <img src="docs/tray/idle.png" width="24"> | waiting for both the remote and a game |
| <img src="docs/tray/error.png" width="24"> | V-Steer can't steer; **Open log** in the menu says why |

Hover the icon to see **Game: Zwift**, **Game: MyWhoosh**, or **Game: waiting**. MyWhoosh stays selected
while its window is open, including when you open the tray. The tooltip also shows the remote's
battery level, which is passed on to Zwift. A notification warns when it drops to 15%.

Right-click the icon for the menu: **Swap + and −**, **Pick another remote…**, **Start with
Windows**, **Open log**, **Open settings folder**, **Help** and **Quit**.

<img src="docs/screens/tray-menu.png" width="302" alt="The V-Steer tray menu with Start with Windows ticked and a Download item for a new version">

**Start with Windows** remembers where `V-Steer.exe` is: after moving it, untick and tick again.

## Updates

When a new version is out, a notification says so and the menu shows **Download**. Download the
new `V-Steer.exe` and replace the old one; your settings stay.

## Settings

Most settings are in the menu. The rest: **Open settings folder**, edit `config.toml` in Notepad,
then quit and start the app again.

| setting | default | what it does |
|---------|---------|--------------|
| `direct` under `[mywhoosh]` | `false` | steer over OpenBikeControl while another window has focus |
| `swap` | `false` | `true`: `+` steers left (menu: **Swap + and −**) |
| `pulse_ms` | `200` | how long one tap holds the steer (50..2000) |
| `address` under `[vs200]` | your remote | menu: **Pick another remote…** |
| `device_name` | `KICKR BIKE PRO 1337` | the name shown in Zwift |
| `address` under `[network]` | auto | your PC's LAN IP, if Zwift can't find the app |
| `check` under `[updates]` | `true` | `false` stops looking for new versions |

## Troubleshooting

- **Zwift doesn't list KICKR BIKE PRO 1337**: Windows may treat your home Wi-Fi as a Public
  network, where the app is blocked. Set it to Private (Settings → Network & internet → your
  network → Private network). Zwift and this PC must be on the same network. With a VPN on,
  disconnect it or set `[network] address`.
- **The remote isn't found**: press a button to wake it (it sleeps after ~30 min). It must not be
  connected to the trainer or another app.
- **See what the app is doing**: quit it from the tray, then start it with `--console`: the log
  shows in a window instead of the tray. In PowerShell: `& "C:\path\to\V-Steer.exe" --console`
  (or add ` --console` to a shortcut's target).
- **The antivirus deletes the exe**: this is a known false alarm for unsigned Python apps; restore
  it from quarantine or [report it](https://github.com/valeraparafin/v-steer/issues).

## Report a problem

[Open an issue](https://github.com/valeraparafin/v-steer/issues/new) and attach the log
(menu: **Open log**, or `%APPDATA%\V-Steer\v-steer.log`).

## What's next

- a clearer tray: what V-Steer is waiting for, and the remote's charge on the icon;
- actions on double presses (Ride On, U-turn, ...), chosen in the menu;
- more cycling apps, starting with MyWhoosh;
- macOS.

See the [milestones](https://github.com/valeraparafin/v-steer/milestones); ideas are welcome as
[issues](https://github.com/valeraparafin/v-steer/issues).

## More

- [How it works, running from source, building](docs/how-it-works.md)
- Credits: [ZwiftBridge](https://github.com/amirlagasse/ZwiftBridge) (MIT),
  [BikeControl](https://github.com/OpenBikeControl/bikecontrol). See [NOTICE](NOTICE).
- License: [MIT](LICENSE)
