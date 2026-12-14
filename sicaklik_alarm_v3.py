#!/usr/bin/env python3
"""
Sıcaklık alarmı - Raspberry Pi 4 + DHT11
=========================================
- DHT11 sensöründen sıcaklık (ve nem) okunur (DATA -> GPIO4).
- Sıcaklık eşiğin altındaysa yeşil LED yanar (GPIO23).
- Eşik aşılırsa kırmızı LED PWM ile yanıp söner (GPIO12, pin 32) ve
  buzzer aynı ritimde öter (GPIO24, BC547 transistör üzerinden).
- Alarm bilgisi UART ile karşı bilgisayara gönderilir (/dev/serial0, 9600 baud).
- Bonus: Karşı bilgisayardan "SET 32" komutuyla eşik değiştirilebilir.

Kurulum (Raspberry Pi OS):
    sudo raspi-config  ->  Interface Options -> Serial Port:
                           login shell = Hayır, serial hardware = Evet   (sonra reboot)
    sudo apt install python3-venv libgpiod3 python3-libgpiod
    python3 -m venv --system-site-packages ~/alarm-env
    source ~/alarm-env/bin/activate
    pip install adafruit-circuitpython-dht pyserial

Çalıştırma:
    source ~/alarm-env/bin/activate
    python sicaklik_alarm_v3.py
"""

import re
import threading
import time

import adafruit_dht
import board
import serial
from gpiozero import LED, OutputDevice, PWMLED, PWMOutputDevice

# ---------------------------------------------------------------- Ayarlar
DHT_PIN = board.D4            # DHT11 DATA ucu -> GPIO4 (fiziksel pin 7)
KIRMIZI_LED_PIN = 12          # GPIO12 = fiziksel pin 32 (donanım PWM pini)
YESIL_LED_PIN = 23
BUZZER_PIN = 24

# Buzzer'a 3.3V/5V verince sürekli bip sesi çıkıyorsa "aktif",
# sadece tık sesi çıkıyorsa "pasif" yaz.
BUZZER_TIPI = "aktif"
PASIF_BUZZER_FREKANSI = 2000  # Hz - sadece pasif buzzer için

UART_PORT = "/dev/serial0"
UART_BAUD = 9600

ALARM_ESIGI = 10.0            # °C - bu değere ulaşınca alarm başlar
HISTEREZIS = 2.0              # °C - alarm, eşik - 2 °C'ye inince biter
YANIP_SONME_PERIYODU = 1.0    # s  - kırmızı LED'in bir sönük-parlak-sönük turu
DURUM_GONDERME_ARALIGI = 2.0  # s  - periyodik sıcaklık mesajı
DONGU_ADIMI = 0.02            # s  - ana döngü 50 Hz çalışır
DHT_OKUMA_ARALIGI = 2.0       # s  - DHT11 saniyede en fazla 1 kez okunabilir
HATA_ESIGI = 5                # art arda bu kadar okuma başarısız olursa HATA bildirilir


# ---------------------------------------------------------------- Sensör
class DHT11Okuyucu(threading.Thread):
    """
    DHT11 yavaş bir sensör ve zaman zaman okuma hatası verir (checksum vb.).
    Bu normaldir. Sensör ayrı bir thread'de okunur, böylece ana döngüdeki
    LED/buzzer zamanlaması hiç takılmaz. Ana döngü sadece son değeri alır.
    """

    def __init__(self, pin):
        super().__init__(daemon=True)
        self.dht = adafruit_dht.DHT11(pin)
        self._kilit = threading.Lock()
        self._sicaklik = None
        self._nem = None
        self._art_arda_hata = 0

    def run(self):
        while True:
            try:
                sicaklik = self.dht.temperature
                nem = self.dht.humidity
                if sicaklik is None:
                    raise RuntimeError("bos okuma")
                with self._kilit:
                    self._sicaklik = float(sicaklik)
                    self._nem = nem
                    self._art_arda_hata = 0
            except RuntimeError:
                # DHT'lerde sık görülen geçici hata: bir sonraki okumada düzelir
                with self._kilit:
                    self._art_arda_hata += 1
            time.sleep(DHT_OKUMA_ARALIGI)

    def son_deger(self):
        """(sıcaklık, nem, hata_var_mı) döndürür."""
        with self._kilit:
            return self._sicaklik, self._nem, self._art_arda_hata >= HATA_ESIGI

    def kapat(self):
        self.dht.exit()


# ---------------------------------------------------------------- Buzzer
class AlarmBuzzer:
    """Aktif buzzer'ı açıp kapatır, pasif buzzer'a PWM ile ses frekansı verir."""

    def __init__(self, pin, tip):
        self.pasif = tip.lower() == "pasif"
        if self.pasif:
            self.cihaz = PWMOutputDevice(pin, frequency=PASIF_BUZZER_FREKANSI)
        else:
            self.cihaz = OutputDevice(pin)

    def ac(self):
        if self.pasif:
            self.cihaz.value = 0.5   # %50 doluluk oranı = kare dalga
        else:
            self.cihaz.on()

    def kapat(self):
        self.cihaz.off()


# ---------------------------------------------------------------- UART
def uart_gonder(ser, mesaj):
    ser.write((mesaj + "\r\n").encode("utf-8"))
    print("UART >", mesaj)


def komut_coz(satir):
    """'SET 32' veya 'SET 32.5' komutundan yeni eşiği çıkarır."""
    parcalar = satir.strip().upper().split()
    if len(parcalar) == 2 and parcalar[0] == "SET":
        try:
            return float(parcalar[1].replace(",", "."))
        except ValueError:
            return None
    return None


def nem_metni(nem):
    return f", nem %{nem:.0f}" if nem is not None else ""


# ---------------------------------------------------------------- Ana program
def main():
    sensor = DHT11Okuyucu(DHT_PIN)
    sensor.start()

    kirmizi = PWMLED(KIRMIZI_LED_PIN)
    yesil = LED(YESIL_LED_PIN)
    buzzer = AlarmBuzzer(BUZZER_PIN, BUZZER_TIPI)
    ser = serial.Serial(UART_PORT, UART_BAUD, timeout=0)

    esik = ALARM_ESIGI
    alarm = False
    alarm_baslangici = 0.0
    son_durum_zamani = 0.0
    hata_bildirildi = False
    gelen_tampon = ""

    uart_gonder(ser, f"BASLADI: esik {esik:.1f} C")

    try:
        while True:
            simdi = time.monotonic()
            sicaklik, nem, hata = sensor.son_deger()

            # --- Karşı bilgisayardan gelen komutlar (bonus)
            if ser.in_waiting:
                gelen_tampon += ser.read(ser.in_waiting).decode("utf-8", errors="ignore")
                *satirlar, gelen_tampon = re.split(r"[\r\n]", gelen_tampon)
                for satir in satirlar:
                    if not satir.strip():
                        continue
                    yeni = komut_coz(satir)
                    if yeni is not None:
                        esik = yeni
                        uart_gonder(ser, f"ESIK: {esik:.1f} C (alarm {esik - HISTEREZIS:.1f} C altinda biter)")
                    else:
                        uart_gonder(ser, "KOMUT HATALI: ornek 'SET 32'")

            # --- Sensör hatası bildirimi (sadece durum değişince)
            if hata and not hata_bildirildi:
                uart_gonder(ser, "HATA: sensor okunamiyor, baglantiyi kontrol edin")
                hata_bildirildi = True
            elif not hata and hata_bildirildi:
                uart_gonder(ser, "BILGI: sensor tekrar okunuyor")
                hata_bildirildi = False

            # --- İlk geçerli okuma gelene kadar bekle
            if sicaklik is None:
                time.sleep(DONGU_ADIMI)
                continue

            # --- Histerezisli durum makinesi: NORMAL <-> ALARM
            if not alarm and sicaklik >= esik:
                alarm = True
                alarm_baslangici = simdi
                uart_gonder(ser, f"ALARM: {sicaklik:.1f} C{nem_metni(nem)} (esik {esik:.1f} C)")
            elif alarm and sicaklik <= esik - HISTEREZIS:
                alarm = False
                uart_gonder(ser, f"NORMAL: {sicaklik:.1f} C{nem_metni(nem)}")

            # --- Çıkışları sür
            if alarm:
                yesil.off()
                # Üçgen dalga: parlaklık 0 -> 1 -> 0 (PWM "nefes alma" efekti)
                faz = ((simdi - alarm_baslangici) % YANIP_SONME_PERIYODU) / YANIP_SONME_PERIYODU
                parlaklik = 1.0 - abs(2.0 * faz - 1.0)
                kirmizi.value = parlaklik
                # Buzzer, LED'in parlak olduğu yarıda öter -> ikisi senkron
                if parlaklik > 0.5:
                    buzzer.ac()
                else:
                    buzzer.kapat()
            else:
                kirmizi.off()
                buzzer.kapat()
                yesil.on()

            # --- Periyodik durum mesajı
            if simdi - son_durum_zamani >= DURUM_GONDERME_ARALIGI:
                durum = "ALARM" if alarm else "NORMAL"
                uart_gonder(ser, f"DURUM: {sicaklik:.1f} C{nem_metni(nem)} {durum}")
                son_durum_zamani = simdi

            time.sleep(DONGU_ADIMI)

    except KeyboardInterrupt:
        print("\nKapatılıyor...")
    finally:
        kirmizi.off()
        yesil.off()
        buzzer.kapat()
        sensor.kapat()
        try:
            uart_gonder(ser, "KAPANDI")
        except serial.SerialException:
            pass
        ser.close()


if __name__ == "__main__":
    main()
