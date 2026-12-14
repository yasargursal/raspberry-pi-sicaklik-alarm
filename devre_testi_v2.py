#!/usr/bin/env python3
"""
Devre testi - Pi 1'de çalıştır
==============================
Her parçayı tek tek dener, sen de gözünle/kulağınla sonucu onaylarsın.
UART testi için önce Pi 2'de şunu çalıştır:
    python3 karsi_bilgisayar.py /dev/serial0

Çalıştırma (Pi 1):
    source ~/alarm-env/bin/activate
    python devre_testi.py
"""

import time

from gpiozero import LED, OutputDevice, PWMLED


def sor(soru):
    cevap = input(f"{soru} (e/h): ").strip().lower()
    return cevap.startswith("e")


sonuclar = {}

print("\n=== 1) Yeşil LED (GPIO23) ===")
yesil = LED(23)
yesil.on()
time.sleep(2)
yesil.off()
sonuclar["Yeşil LED"] = sor("Yeşil LED 2 saniye yandı mı?")

print("\n=== 2) Kırmızı LED, PWM (GPIO12, pin 32) ===")
kirmizi = PWMLED(12)
kirmizi.pulse(fade_in_time=1, fade_out_time=1)
time.sleep(4)
kirmizi.off()
sonuclar["Kırmızı LED (PWM)"] = sor("Kırmızı LED yavaşça parlayıp söndü mü?")

print("\n=== 3) Buzzer, transistör üzerinden (GPIO24) ===")
buzzer = OutputDevice(24)
buzzer.on()
time.sleep(1)
buzzer.off()
sonuclar["Buzzer"] = sor("1 saniye SÜREKLİ bip sesi duydun mu? (sadece tık duyduysan h)")

print("\n=== 4) DHT11 (GPIO4) ===")
try:
    import adafruit_dht
    import board

    dht = adafruit_dht.DHT11(board.D4)
    basarili = 0
    for i in range(5):
        try:
            print(f"  Okuma {i + 1}: {dht.temperature} °C, nem %{dht.humidity}")
            basarili += 1
        except RuntimeError as e:
            print(f"  Okuma {i + 1}: hata ({e})")
        time.sleep(2)
    dht.exit()
    sonuclar["DHT11"] = basarili >= 3
except ImportError:
    print("  adafruit-circuitpython-dht kurulu değil, test atlandı.")
    sonuclar["DHT11"] = False

print("\n=== 5) UART -> Pi 2 ===")
try:
    import serial

    with serial.Serial("/dev/serial0", 9600, timeout=1) as ser:
        for i in range(3):
            ser.write(f"TEST {i + 1}\r\n".encode())
            time.sleep(0.5)
    sonuclar["UART"] = sor("Pi 2'nin ekranında TEST 1, TEST 2, TEST 3 göründü mü?")
except Exception as e:
    print(f"  UART açılamadı: {e}")
    sonuclar["UART"] = False

print("\n=== SONUÇ ===")
for parca, ok in sonuclar.items():
    print(f"  {'✓' if ok else '✗'} {parca}")
