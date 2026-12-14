#!/usr/bin/env python3
"""
Karşı bilgisayar (Pi 2) - UART alıcı
=====================================
Pi 1'den GPIO UART hattı üzerinden gelen alarm mesajlarını zaman damgasıyla
gösterir ve alarm satırlarını alarm_log.txt dosyasına yazar.
Klavyeden yazılan satırlar Pi 1'e gönderilir (ör. "SET 32" -> eşiği 32 °C yapar).

Kurulum:
    sudo apt install python3-serial

Çalıştırma:
    python3 karsi_bilgisayar.py /dev/serial0
"""

import sys
import threading
from datetime import datetime

import serial
from serial.tools import list_ports

BAUD = 9600
LOG_DOSYASI = "alarm_log.txt"

KIRMIZI = "\033[91m"
YESIL = "\033[92m"
SARI = "\033[93m"
SIFIRLA = "\033[0m"


def port_sec():
    if len(sys.argv) > 1:
        return sys.argv[1]

    portlar = list(list_ports.comports())
    if not portlar:
        sys.exit("Seri port bulunamadı.")
    if len(portlar) == 1:
        return portlar[0].device

    for i, p in enumerate(portlar):
        print(f"[{i}] {p.device} - {p.description}")
    secim = int(input("Port numarası: "))
    return portlar[secim].device


def dinle(ser):
    while True:
        try:
            satir = ser.readline().decode("utf-8", errors="ignore").strip()
        except serial.SerialException:
            print("Bağlantı koptu.")
            return
        if not satir:
            continue

        zaman = datetime.now().strftime("%H:%M:%S")
        if satir.startswith("ALARM"):
            print(f"{KIRMIZI}[{zaman}] {satir}{SIFIRLA}\a")
            with open(LOG_DOSYASI, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {satir}\n")
        elif satir.startswith("NORMAL"):
            print(f"{YESIL}[{zaman}] {satir}{SIFIRLA}")
        elif satir.startswith(("HATA", "KOMUT")):
            print(f"{SARI}[{zaman}] {satir}{SIFIRLA}")
        else:
            print(f"[{zaman}] {satir}")


def main():
    port = port_sec()
    ser = serial.Serial(port, BAUD, timeout=1)
    print(f"{port} dinleniyor ({BAUD} baud). Eşik değiştirmek için 'SET 32' yaz, çıkmak için Ctrl+C.\n")

    threading.Thread(target=dinle, args=(ser,), daemon=True).start()

    try:
        while True:
            komut = input()
            if komut.strip():
                ser.write((komut.strip() + "\r\n").encode("utf-8"))
    except (KeyboardInterrupt, EOFError):
        print("\nÇıkılıyor.")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
