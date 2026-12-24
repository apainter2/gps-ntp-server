# Hardware

| Part | Detail |
|---|---|
| Computer | Raspberry Pi 3 Model B+ |
| GPS board | "Raspberry Pi GPS Board Rev 2.5, (C) 2014 M0UPU", 26-pin header |
| Receiver | u-blox `MAX-M8Q-0-00`, firmware 2.01 (75331), protocol 15.00 |
| Antenna | SMA socket on the board |
| Serial | GPIO 14 and 15 (`/dev/ttyAMA0`), 9600 baud |
| PPS | GPIO 18, also shown by the PPS light |
| Backup battery | CR2032 under the board |
| Clock chip | None. Linux has no time at power on until chrony gets it |

The battery keeps the receiver's own memory and clock while the power is off. Linux cannot read it. A good CR2032 reads about 3 V. The old cell was flat and was replaced on 2026-12-23. The board says to connect the jumper only when no battery is fitted.

The board has no ID chip, so the Pi cannot report its make or serial number. No datasheet for Rev 2.5 was found. The [u-blox MAX-M8 datasheet](https://content.u-blox.com/sites/default/files/MAX-M8-FW3_DataSheet_UBX-15031506.pdf) covers the later `-0-10` module on firmware 3.01, so its figures may differ.

## Photos

| Top | Underside |
|---|---|
| ![Top of the GPS board](images/hat-top.jpg) | ![Underside with the coin cell](images/hat-underside.jpg) |

![Side view](images/hat-side.jpg)
