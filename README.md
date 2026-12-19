# Printly · Flößer Lädle

Mobiler Druckservice für einen Raspberry Pi mit bestehendem CUPS. Ein Portainer-Stack baut beide Images aus diesem Repository. Keine lokale Python-Installation, keine zusätzlichen Skripte auf dem Host.

## Voraussetzungen

- Raspberry Pi OS 64 Bit mit NetworkManager, Docker Standalone und Portainer. Kein Swarm. Für die erste Installation braucht der Pi Internet per LAN.
- Feste LAN-Adresse für die Verwaltung und ein **freier, ausschließlich für Printly vorgesehener** WLAN-Adapter mit AP-Modus, freigeschaltetem Funk und eingestelltem WLAN-Land. Den Adapter für die Fernwartung keinesfalls auswählen. Printly nimmt das Gerät während des Stackbetriebs aus der NetworkManager-Verwaltung und setzt es beim regulären Stop wieder auf verwaltet.
- CUPS läuft auf dem Pi. Der Socket /run/cups/cups.sock muss für UID 10001 zugänglich sein. Die gewünschte Druckerwarteschlange muss lokale Aufträge ohne Passwort annehmen. Den exakten Namen findest du in der CUPS-Druckerübersicht oder mit `lpstat -p`.
- 10.77.0.0/24 muss frei sein. Auf dem Kundenadapter müssen DHCP und DNS frei sein. Keine weiteren Hotspot-Dienste. TCP 8787 auf der LAN-IP und TCP 8080 auf dem Pi für Printly reservieren. Die Filterregeln sperren den lokalen Eingang auf 8080 über andere Schnittstellen während des Betriebs. Bestehende Firewallregeln können DHCP, DNS oder HTTP zusätzlich blockieren.

## Installation ausschließlich in Portainer

1. **Stacks → Add stack → Repository** öffnen. Name `printly`.
2. Repository URL `https://github.com/fatih4159/printly.git`, Reference `refs/heads/main`, Compose path `docker-compose.yml`. Keine GitHub-Anmeldung nötig.
3. Unter **Environment variables** die Werte eintragen.

| Variable | Wert |
|---|---|
| ADMIN_IP | Feste LAN-IP des Pi, z. B. 192.168.178.40 |
| ADMIN_PASSWORD | Eigenes zufälliges Passwort mit mindestens 12 Zeichen |
| PRINTER | Exakter CUPS-Name, z. B. Brother_DCP_7030 |
| WIFI_INTERFACE | Freier Adapter, standardmäßig wlan0 |
| COUNTRY | WLAN-Land, standardmäßig DE |

4. **Deploy the stack** wählen. Dann unter Containers die Logs von web und radio prüfen.
5. Im vertrauenswürdigen LAN `http://<ADMIN_IP>:8787` öffnen und mit dem Admin-Passwort anmelden. Für Updates in Portainer einen erneuten Build aus dem aktuellen Repository auslösen.

## Erster Auftrag und Funktionstest

1. **Neuer Auftrag** starten. Nach dem WLAN-Start erscheint ein QR-Code für Printly-Nummer. Jeder Auftrag bekommt ein neues WPA2-Passwort. Immer nur ein Upload gleichzeitig. Bereits eingegangene Aufträge bleiben separat zur Freigabe verfügbar.
2. Am Kundenhandy scannen, Beitritt bestätigen und bei der Rückfrage „Ohne Internet“ verbunden bleiben. Das Captive Portal nutzt DNS und HTTP. Falls es nicht erscheint, **http://10.77.0.1/** ausdrücklich mit http im Browser öffnen. Bei Bedarf VPN oder privates DNS pausieren. Die App fängt kein HTTPS ab.
3. Eine Testdatei hochladen (PDF ohne Passwort bis 100 Seiten, JPG oder PNG, bis 20 MiB, Bilder bis 24 Megapixel). Nach Annahme wird das WLAN geschlossen. Der QR-Code verfällt spätestens nach zehn Minuten. Bei Abbruch am Tresen einen neuen Auftrag starten.
4. Prüfen, dass noch nichts gedruckt wurde. Im Backend bei Bedarf PDF herunterladen, Anzahl wählen, Freigabe markieren und **Drucken** drücken. Die Ansicht bei Bedarf neu laden. CUPS übernimmt A4 und die voreingestellten Druckeroptionen. Ein Beleg bestätigt die Übergabe. Papierausgabe am Gerät kontrollieren.
5. Bei unklarem Status zuerst die CUPS-Warteschlange und den Drucker prüfen. Nur bei fehlendem Auftrag zurücksetzen und neu freigeben. Löschen in Printly storniert keine CUPS-Jobs.

## Betrieb und Grenzen

Die Web-App läuft ohne zusätzliche Rechte. Der Funkcontainer nutzt Host-Netzwerk, NET_ADMIN, den System-D-Bus und eine eigene nftables-Tabelle inet printly. Damit hat er weitreichenden Zugriff auf das Host-Netzwerk. Nur vertrauenswürdigen Code deployen. Bei hartem Abbruch den Stack neu starten und regulär stoppen, damit die Netzwerkregeln entfernt werden. Bei einem bereits verbundenen Adapter bricht der Start ab. Bei WLAN-Problemen die radio-Logs auf belegte Ports, rfkill und Treiberfehler prüfen.

Die Verwaltung nutzt HTTP im internen LAN. Keine Portweiterleitung ins Internet einrichten. Für ein gemeinsam genutztes LAN HTTPS per Reverse Proxy ergänzen und direkten Zugriff einschränken. Auch der lokale Upload nutzt HTTP innerhalb des geschützten WLANs. Wer den QR-Code kennt, kann den freien Upload belegen. Den Code jeweils nur dem Kunden zeigen. Das Passwort ist für Portainer-Administratoren als Umgebungsvariable sichtbar.

Printly entfernt die eigene PDF nach erfolgreicher Übergabe, bei manueller Löschung oder nach spätestens ca. 24 Stunden ab Anlage bei laufendem Betrieb. CUPS-Aufbewahrung, Downloads, Logs und Backups separat verwalten. Die PDF-Prüfung ist kein Virenscanner. Unbekannte Dokumente nur mit aktualisierter Software öffnen. Nach einem Neustart erneut anmelden.

## Entwicklung

Mit Python 3.12 in einer virtuellen Umgebung `pip install -r requirements.txt` und `python -m unittest` ausführen. Tests verwenden ein temporäres Verzeichnis und einen simulierten lp-Aufruf. Für WLAN und echten Druck den Funktionstest auf dem Pi durchführen.
