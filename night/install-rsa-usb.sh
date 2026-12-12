#!/usr/bin/env bash
# USB rights for the Tektronix RSA306B (step 3 of specs/INSTALL-passive-fusion.md). Run: bash ~/hackdrone/night/install-rsa-usb.sh
set -euo pipefail
sudo cp ~/hackdrone/vendor/tekrsa/cyusb.conf /etc/cyusb.conf
sudo groupadd -f plugdev
sudo usermod -aG plugdev "$USER"
echo 'SUBSYSTEM=="usb", ATTR{idVendor}=="0699", MODE="0666", GROUP="plugdev", ATTR{power/autosuspend}="-1", ATTR{power/control}="on", ATTR{bMaxPower}="500mA"' | sudo tee /etc/udev/rules.d/Tektronix.rules >/dev/null
sudo chmod a+r /etc/udev/rules.d/Tektronix.rules
sudo udevadm control --reload-rules
sudo udevadm trigger
ls -l /etc/cyusb.conf /etc/udev/rules.d/Tektronix.rules && getent group plugdev && echo "OK : droits USB du RSA306B installés"
