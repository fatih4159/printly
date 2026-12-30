# Printly · Flößer Lädle

Mobiler Druckservice für einen Raspberry Pi mit bestehendem CUPS. Ein Portainer-Stack baut beide Images aus diesem Repository. Keine lokale Python-Installation, keine zusätzlichen Skripte auf dem Host.

## Online-Zugang für Kunden

1. In Cloudflare einen eigenen, remote verwalteten Tunnel für diesen Pi anlegen. Published application route für `printly.cynefa.com` auf **HTTP** `127.0.0.1:8081` setzen. Host-Header unverändert lassen, HTTPS am Edge erzwingen und Cache für den Host umgehen. Keine Route zur Verwaltung auf 8787 einrichten.
2. Nur den Token aus dem Installationsbefehl als `TUNNEL_TOKEN` in Portainer setzen. Nicht in Git speichern. Bei bestehendem Stack main neu abrufen, Images neu bauen und Stack aktualisieren.
3. Über Mobilfunk https://printly.cynefa.com öffnen. Einen Testauftrag anlegen und den persönlichen QR mit der Handykamera öffnen. Upload und Scan-Download prüfen. Nach Abschluss darf der QR keinen Zugang mehr gewähren.

Online werden Kundendokumente über Cloudflare übertragen. Datenschutzhinweise vor Einsatz prüfen. Kunden-PIN und QR-Code vertraulich behandeln. Beide funktionieren online und lokal. Nach fünf falschen PIN-Eingaben ist die PIN für diesen Auftrag auf beiden Zugangswegen gesperrt. Der QR-Code bleibt gültig. Im isolierten Kunden-WLAN weiterhin http://printly.local manuell öffnen und den vierstelligen Code eingeben oder den QR innerhalb der Seite einlesen. WLAN und radio bleiben erforderlich.

## Voraussetzungen

- Raspberry Pi OS 64 Bit mit NetworkManager, Docker Standalone und Portainer. Kein Swarm. Für die erste Installation braucht der Pi Internet per LAN.
- Feste LAN-Adresse für die Verwaltung und ein **freier, ausschließlich für Printly vorgesehener** WLAN-Adapter mit AP-Modus, freigeschaltetem Funk und eingestelltem WLAN-Land. Den Adapter für die Fernwartung keinesfalls auswählen. Printly nimmt das Gerät während des Stackbetriebs aus der NetworkManager-Verwaltung und setzt es beim regulären Stop wieder auf verwaltet.
- Für Warteschlangendruck läuft CUPS auf dem Pi. Der Socket /run/cups/cups.sock muss für UID 10001 zugänglich sein. Die gewünschte Druckerwarteschlange muss lokale Aufträge ohne Passwort annehmen. Den exakten Namen findest du in der CUPS-Druckerübersicht oder mit `lpstat -p`.
- 10.77.0.0/24 muss frei sein. Auf dem Kundenadapter müssen DHCP und DNS frei sein. Keine weiteren Hotspot-Dienste. TCP 8787 auf der LAN-IP und TCP 8080 auf dem Pi für Printly reservieren. Die Filterregeln sperren den lokalen Eingang auf 8080 über andere Schnittstellen während des Betriebs. Bestehende Firewallregeln können DHCP, DNS oder HTTP zusätzlich blockieren.

## Installation ausschließlich in Portainer

1. **Stacks → Add stack → Repository** öffnen. Name `printly`.
2. Repository URL `https://github.com/fatih4159/printly.git`, Reference `refs/heads/main`, Compose path `docker-compose.yml`. Keine GitHub-Anmeldung nötig.
3. Unter **Environment variables** die Werte eintragen.

| Variable | Wert |
|---|---|
| ADMIN_IP | `auto` (Standard) oder eine dem Pi tatsächlich zugewiesene IP |
| ADMIN_INTERFACE | Verwaltungsanschluss für auto, standardmäßig `eth0` |
| ADMIN_PIN | Eigene vierstellige PIN (Ziffern 0–9, auch mit führender Null) |
| PRINTER | Optionaler CUPS-Standard, z. B. Brother_DCP_7030 |
| WIFI_INTERFACE | Freier Adapter, standardmäßig wlan0 |
| COUNTRY | WLAN-Land, standardmäßig DE |

4. **Deploy the stack** wählen. Dann unter Containers die Logs von web und radio prüfen.
5. Im vertrauenswürdigen LAN die im web-Log unter Printly Admin angezeigte Adresse öffnen und mit der Admin-PIN anmelden. Für Updates in Portainer einen erneuten Build aus dem aktuellen Repository auslösen.

## Erster Auftrag und Funktionstest

1. Beide Images neu bauen. Das WPA2-WLAN **Printly** bleibt aktiv. Das Passwort entsteht beim ersten Start im jobs-Volume. Der WLAN-QR auf der Übersichtsseite kann am Tresen ausgehängt werden. Ein aktiver Auftrag zur Zeit, bis zu zwölf verbundene Geräte. Nach **Druck starten** den persönlichen Auftragscode nur dem Kunden zeigen.
2. Mit Printly verbinden und trotz fehlendem Internet verbunden bleiben. Unter http://printly.local den vierstelligen Kundencode vom Tresen eingeben oder den persönlichen QR-Code scannen. Das Kamerafoto wird mit lokal eingebundenem jsQR im Browser gelesen. Alternativ die normale Handykamera zum Öffnen des QR-Links nutzen. Bei Problemen im WLAN-Fenster Safari oder Chrome öffnen. Der Build benötigt Zugriff auf npm, der laufende Betrieb nicht.
3. Bis zu zehn Testdateien gemeinsam hochladen (PDF ohne Passwort bis 100 Seiten, JPG oder PNG, zusammen bis 20 MiB und maximal 100 Seiten, Bilder bis 24 Megapixel). Nach der Bestätigung endet der Auftragszugang. Der QR-Code verfällt spätestens nach zehn Minuten. Bei Abbruch am Tresen einen neuen Auftrag starten.
4. Prüfen, dass noch nichts gedruckt wurde. Im Backend bei Bedarf PDF herunterladen, Anzahl wählen, Freigabe markieren und **Drucken** drücken. Die Ansicht bei Bedarf neu laden. CUPS übernimmt A4 und die voreingestellten Druckeroptionen. Ein Beleg bestätigt die Übergabe. Papierausgabe am Gerät kontrollieren.
5. Bei unklarem Status zuerst die CUPS-Warteschlange und den Drucker prüfen. Nur bei fehlendem Auftrag zurücksetzen und neu freigeben. Löschen in Printly storniert keine CUPS-Jobs.

## Betrieb und Grenzen

Die Web-App läuft ohne zusätzliche Rechte. Der Funkcontainer nutzt Host-Netzwerk, NET_ADMIN, den System-D-Bus und eine eigene nftables-Tabelle inet printly. Damit hat er weitreichenden Zugriff auf das Host-Netzwerk. Nur vertrauenswürdigen Code deployen. Bei hartem Abbruch den Stack neu starten und regulär stoppen, damit die Netzwerkregeln entfernt werden. Bei einem bereits verbundenen Adapter bricht der Start ab. Bei WLAN-Problemen die radio-Logs auf belegte Ports, rfkill und Treiberfehler prüfen.

Die Verwaltung nutzt HTTP im internen LAN. Keine Portweiterleitung ins Internet einrichten. Für ein gemeinsam genutztes LAN HTTPS per Reverse Proxy ergänzen und direkten Zugriff einschränken. Auch der lokale Upload nutzt HTTP innerhalb des geschützten WLANs. Wer den QR-Code kennt, kann den freien Upload belegen. Den Code jeweils nur dem Kunden zeigen. Die Admin-PIN ist für Portainer-Administratoren als Umgebungsvariable sichtbar.

Printly entfernt die eigene PDF bei manueller Löschung oder nach spätestens ca. 24 Stunden ab Anlage bei laufendem Betrieb. CUPS-Aufbewahrung, Downloads, Logs und Backups separat verwalten. Die PDF-Prüfung ist kein Virenscanner. Unbekannte Dokumente nur mit aktualisierter Software öffnen. Nach einem Neustart erneut anmelden.

## Entwicklung

Mit Python 3.12 in einer virtuellen Umgebung `pip install -r requirements.txt` und `python -m unittest` ausführen. Tests verwenden ein temporäres Verzeichnis und einen simulierten lp-Aufruf. Für WLAN und echten Druck den Funktionstest auf dem Pi durchführen.

## Scanservice mit QR-Code

Beim Update in Portainer den Stack aus Git neu bauen und das bestehende Volume jobs beibehalten. Die Tabelle scans entsteht automatisch. Über die Oberfläche können mehrere Kunden vorgemerkt werden. Es gibt jeweils einen aktiven WLAN-Auftrag für Druck oder Scan.

1. Unter **Scannen** ein Kürzel eintragen und **Kunde vormerken** wählen. An der Auftragsnummer lassen sich auch gleiche Kürzel unterscheiden.
2. Beim passenden Kunden **Auswählen & QR-Code starten** drücken. Nach dem WLAN-Beitritt den persönlichen Code in der Webansicht scannen. Erst dann erscheint der Wartehinweis.
3. Am Admin-Gerät **Seite für … scannen** wählen. Jede neue Seite wird an das PDF des ausgewählten Kunden angehängt. Alternativ mit der Handykamera fotografieren oder eine Datei importieren (JPEG, PNG oder ungeschütztes PDF, kein HEIC). Bei der Kamera handelt es sich um ein Foto ohne automatische Perspektivkorrektur. Pro Auftrag insgesamt maximal 100 Seiten und 50 MiB.
4. **PDF prüfen** und nach dem letzten Scan die Aufteilung wählen. Eine PDF, jede Seite einzeln oder pro Seite eine PDF-Nummer. Seiten derselben Nummer bleiben in Scanreihenfolge. Leere Nummern entfallen. **Download freigeben** speichert die Aufteilung. Abgerechnet wird einmal pro Auftrag unabhängig von der Anzahl der PDFs. Die separate sechsstellige PIN nur dem Kunden mitteilen. Er kann jede PDF oder alle zusammen im ZIP laden. Nach Widerruf kann die Gruppierung geändert werden.
5. Die Kundenseite aktualisiert sich automatisch. Falls das WLAN-Fenster den Download blockiert, die lokale Adresse in Safari oder Chrome öffnen. Nach fünf falschen PINs pausieren und erneut auswählen.
6. Nach erfolgreichem Speichern **Auftrag abschließen** wählen. Das beendet den Kundenzugang und behält die Dokumente für Nachdrucke. Bis dahin sind erneute Downloads mit der PIN möglich. **Freigabe zurückziehen** sperrt weitere Downloads. Bereits gespeicherte Kopien bleiben auf dem Handy.
7. **Pausieren & Kunde wechseln** sperrt den Auftragscode. Nach 15 Minuten läuft eine Scansitzung ebenfalls ab. Erneute Auswahl erhält das PDF, erneuert Auftragscode und PIN und erfordert eine neue Freigabe. Die Auftragsdaten werden spätestens nach rund 24 Stunden ab Anlage im laufenden Betrieb entfernt.

### Scanner in Portainer

Der Webcontainer enthält SANE und scanimage. CUPS übernimmt nur das Drucken. Unter **Geräte** die erkannten Geräte prüfen. Ohne Vorgabe verwendet scanimage das Standardgerät. Optionale Stack-Variablen sind `SCAN_DEVICE` (exakter SANE-Gerätename aus der Suche) und `SCANNER_GID` (numerische Gruppe des USB-Geräts auf dem Host mit Lese- und Schreibzugriff, Vorgabe 46). Bei einem Netzwerkgerät muss das entsprechende SANE-Backend eingerichtet sein.

Der Stack bindet /dev/bus/usb ein und erlaubt USB-Geräte der Major-Nummer 189. Der Prozess läuft als UID 10001, die Host-Dateirechte gelten weiterhin. Bei ausschließlicher Kamera- oder Dateinutzung können USB-Mount, group_add und device_cgroup_rules entfallen. Kein privilegierter Container erforderlich.

Für den Brother DCP-7030 (04f9:01ea) gibt es zusätzlich einen experimentellen USB-Direktscan ohne brscan3. Das Web-Image baut den Helfer nativ für Linux, auch ARM64. Protokollreferenz https://github.com/tm4n/dcp7030. Nach einem Neubau unter Geräte die direkte Scanquelle auswählen und speichern. A4 in Graustufen, 300 dpi. Nach erneutem Anschließen die USB-Adresse neu auswählen. Keine gleichzeitigen Drucke. Vor dem Kundeneinsatz Vollständigkeit und Graustufen mit einer Testseite prüfen. Kamera und Import bleiben verfügbar. Die PIN ist ein zusätzlicher Zugriffsschutz, die Übertragung bleibt lokales HTTP im WPA2-WLAN.

## Startfehler „Cannot assign requested address“ (Errno 99)

In Portainer unter Stacks → printly die bisherige ADMIN_IP auf `auto` ändern und ADMIN_INTERFACE auf den kabelgebundenen LAN-Adapter setzen (meist eth0). Stack mit neu gebauten Images aus Git aktualisieren. Bei bereits gesetzter IP bleibt diese bewusst verbindlich. Die Automatik verwendet die primäre private IPv4-Adresse des gewählten Adapters beim Start, schließt das Kundennetz aus und wartet bei fehlender Adresse. Bei einem späteren IP-Wechsel den Webcontainer neu starten. Für den Dauerbetrieb empfiehlt sich eine DHCP-Reservierung.

Unter Containers → printly-web-1 → Logs die Zeile „Listening at“ mit Port 8787 prüfen. Port 8080 gehört zum Kundenportal. Bei weiterhin fehlender Adresse prüfen, ob der Pi per LAN verbunden ist und das Host-Netzwerk verwendet wird. Keine Portfreigabe im Router erforderlich.

## Auftragsübersicht und Preise

Im Adminbereich unter **Preise** die Eurobeträge für die erste und jede weitere Seite getrennt für Druck und Scan speichern. Vorgabe für Druck ist 0,50 € für Seite eins. Solange der Folgepreis leer ist, erscheint bei mehreren Seiten kein Gesamtpreis. Scans kosten standardmäßig einmal 0,25 € mit 0,00 € pro Folgeseite. Die Berechnung verwendet ganze Cent. Die erste Seite zählt einmal pro Auftrag, auch bei mehreren Dateien und Exemplaren.
Die Preisvorschau zeigt sofort die Beträge für 1, 2, 3, 5 und 10 Seiten. Auf der Auftragsseite stehen die erste Seite, Anzahl und Einzelpreis der Folgeseiten, deren Zwischensumme und der Gesamtbetrag. Bei älteren Freigaben ohne gespeicherte Einzelpreise erscheint nur der damals gespeicherte Gesamtbetrag.


Die Übersicht enthält alle noch vorhandenen Aufträge der letzten 24 Stunden, einschließlich abgelaufener und an CUPS übergebener Aufträge. Ein Klick auf einen Auftrag öffnet eine eigene Seite mit Dokumenten, Seitenzahlen, Preisübersicht und den passenden Aktionen. Vorherige Aufträge haben keine gespeicherten Originalnamen. Neue Uploads werden in Auswahlreihenfolge in einem PDF zusammengefasst. Druckpreis und Ausrichtung werden bei der Übergabe gespeichert, der Scanpreis bei Freigabe. Die Preise sind Kalkulationswerte, keine Zahlungsbestätigungen. Originalnamen verschwinden mit dem Auftrag. Das Druck-PDF bleibt für Nachdrucke bis zur Auftragslöschung verfügbar.

Hochformat und Querformat werden als CUPS-Option orientation-requested=3 bzw. 4 mit fit-to-page übergeben. Mit dem verwendeten Treiber beide Varianten testen.

## Kundenadresse

Beide Images in Portainer neu bauen. Das Funkmodul veröffentlicht printly.local per mDNS auf dem aktiven Kundenadapter und beantwortet DNS über dnsmasq. UDP 5353 für mDNS auf diesem Adapter erlauben. Bei Namenskonflikten oder fehlender mDNS-Unterstützung direkt http://10.77.0.1/ öffnen. Die Admin-Adresse bleibt unverändert.

## Geräte im Adminbereich

Nach dem Update den Webcontainer in Portainer aus Git neu bauen. **Geräte** öffnen, Druckziel und Scanquelle unabhängig auswählen, dann **Geräte speichern**. Die Auswahl liegt im vorhandenen jobs-Volume und gilt für alle Admin-Geräte. Über **Portainer-Vorgaben** erneut PRINTER und SCAN_DEVICE verwenden. Bei abgezogenem Gerät **Erneut suchen** wählen. Nach einem USB-Portwechsel kann sich die SANE-Kennung ändern.

- **CUPS** zeigt lokal konfigurierte Warteschlangen an. PRINTER ist optional. Für diesen Modus muss der CUPS-Socket erreichbar sein.
- **USB** zeigt direkt erkannte Brother-Drucker mit eindeutig passender brlaser-Modellbeschreibung. Printly verwendet lokale CUPS-Filter und das USB-Backend im Webcontainer ohne Übergabe an die CUPS-Warteschlange des Pi. Nur bei freiem Drucker einsetzen. Keine parallelen Druckaufträge von anderen Anwendungen an dasselbe Gerät senden. Die Druckdaten werden vor der Übertragung lokal konvertiert. Andere Modelle über eine passende CUPS-Warteschlange einrichten.
- **Scanner** zeigt Geräte aus scanimage -L. Die Druckererkennung sagt nichts über die Unterstützung des Scanners aus. Ein fehlender SANE-Treiber lässt sich durch die Geräteauswahl nicht ersetzen.
- Die optionalen Variablen PRINTER_GID (Vorgabe 7) und SCANNER_GID (Vorgabe 46) stehen für die numerischen Gruppen mit Zugriff auf die jeweiligen USB-Geräte. Bei Problemen die Rechte am Host prüfen. USB-Geräte werden über /dev/bus/usb eingebunden.
- Nach dem Speichern einen einseitigen Testdruck und einen Testscan durchführen. Bei unklarem Druckstatus die Ausgabe am Gerät und bei Warteschlangendruck zusätzlich CUPS kontrollieren, bevor erneut freigegeben wird.

## Direktdruck im Adminbereich

Unter **Aufträge → Direktdruck → Dateien drucken** bis zu zehn PDF-, JPG- oder PNG-Dateien auswählen (zusammen 20 MB, 100 Seiten). Auf der folgenden Auftragsseite das PDF prüfen, Ausrichtung und Exemplare wählen und den Druck freigeben. Ein laufender Kundenauftrag bleibt aktiv. Für den Direktdruck ist kein Kunden-WLAN oder QR-Code erforderlich.

Unter **Scan drucken** in einem Scanauftrag entsteht eine eigenständige Druckkopie. Bei bereits freigegebenen, aufgeteilten Scans lässt sich auch eine einzelne Teil-PDF auswählen. Die Kopie hat eine eigene Druckabrechnung und bleibt unabhängig von der Scanfreigabe. Nicht benötigte Kopien separat löschen.

## Umstellung auf PIN-Anmeldung

Vor dem Update im Printly-Stack unter Environment variables den Eintrag ADMIN_PASSWORD durch ADMIN_PIN ersetzen und eine eigene vierstellige PIN als Wert eintragen. Das Web-Image aus Git neu bauen und den Stack aktualisieren. Es gibt keine Standard-PIN. Ohne vier gültige Ziffern startet der Webdienst nicht. Zum Ändern der PIN den Wert in Portainer ersetzen und den Webcontainer mit der neuen Konfiguration neu erstellen.

Nach fünf Fehlversuchen innerhalb von 15 Minuten ist die Anmeldung für alle Geräte gesperrt, bis der älteste Versuch aus dem Zeitfenster fällt. Erfolgreiches Anmelden setzt den Zähler zurück. Die sechsstelligen PINs für Scan-Downloads und das WLAN-Passwort bleiben unabhängig davon.

## Kundencode

Bei einem neuen Druckauftrag oder der Auswahl eines Scankunden erzeugt Printly automatisch vier Ziffern. Den Code auf der Admin-Auftragsseite nur dem jeweiligen Kunden zeigen. Das gemeinsame WLAN kennt die Zuordnung zum Auftrag noch nicht. Nach dem Verbinden gibt der Kunde den Code auf http://printly.local ein. Alternativ funktioniert der persönliche QR-Code.

Nach fünf Fehlversuchen ist die Zahleneingabe für diesen Auftrag gesperrt. Auf der Auftragsseite unter **Zugang erneuern** einen neuen Code erzeugen. Das beendet auch alle bisherigen Kundensitzungen dieses Auftrags und ersetzt seinen QR-Code. Die Laufzeit verlängert sich dadurch nicht. Die vierstellige Admin-PIN sowie die separate sechsstellige PIN zum Herunterladen freigegebener Scans bleiben unabhängig.

## Kundenbestätigung und Nachdruck

Über **Dateien hinzufügen** können Kunden mehrere Uploads nacheinander durchführen. Dateinamen und Seitenzahlen erscheinen vor der Bestätigung. Einzelne Dateien können entfernt werden. Die Grenzen von 10 Dateien, 20 MB Upload und 100 Seiten gelten für die gesamte Liste. Erst **Druckauftrag bestätigen** übergibt die Liste an die Verwaltung zur Druckfreigabe. Unbestätigte Uploads werden bei Ablauf, Löschung oder Erneuerung des Zugangscodes verworfen.

Nach der Übergabe an CUPS oder USB unter **Aufträge → Auftrag öffnen → Nachdruck** die gewünschten Dokumente markieren. **Erneut drucken** erstellt einen separaten Auftrag mit den aktuellen Preisen und eigener Druckfreigabe. Das Original bleibt unverändert. Jede Druckkopie wird unabhängig aufbewahrt. Alle Kopien bei Bedarf einzeln löschen. Die automatische Löschung erfolgt rund 24 Stunden nach Anlage des jeweiligen Auftrags. Vor dem Update bereits gelöschte PDFs stehen nicht für einen Nachdruck zur Verfügung.

## Auftrag abschließen

**Auftrag abschließen** behält die Dokumente und beendet bei Scans den Kundenzugang. Unter **Aufträge → Abgeschlossen** lassen sich die PDFs bis zur angezeigten Löschfrist prüfen und erneut drucken. Der Abschluss verlängert die Aufbewahrung von rund 24 Stunden ab Anlage nicht. Der Nachdruck erhält einen eigenen Auftrag. Bei einem noch nicht gedruckten Dokument erstellt **Ohne Druck abschließen** keinen Druckauftrag beim Gerät. **Auftrag löschen → Endgültig löschen** entfernt den gewählten Auftrag sofort.

## Auftragsbestätigung und Löschung

Kunden sehen die Hinweise zur Datenverarbeitung und Haftung vor dem Upload und bestätigen sie mit der endgültigen Dateiliste. Ein Scan erfordert vor der ersten Seite die Bestätigung in der Kundenansicht oder die Erfassung der tatsächlich erfolgten Bestätigung am Tresen. Der Direktdruck zeigt den Hinweis vor der Übernahme. Printly speichert Textversion, Zeitpunkt und Bestätigungsweg beim Auftrag und entfernt den Eintrag mit dem Auftrag.

Die Kurzinfo ersetzt keine vollständige Datenschutzinformation. Vor dem Einsatz Angaben zum Verantwortlichen, Kontakt, Rechtsgrundlage, Empfängern, Aufbewahrung, Betroffenenrechten und Beschwerdemöglichkeit am Einsatzort prüfen und bereitstellen. Aufbewahrung für Nachdrucke sowie Löschung in CUPS, Drucker und Backups gesondert prüfen. Die Anzeige nennt den geplanten Löschzeitpunkt ab Anlage des Auftrags. Die Bereinigung erfolgt im laufenden Betrieb ungefähr einmal pro Minute und beim Neustart. Laufende Druckübergaben sind ausgenommen.

## Admin im LAN

Beide Container aus Git neu bauen. Der Funkcontainer nutzt dieselbe ADMIN_IP und dasselbe ADMIN_INTERFACE wie der Webcontainer. Bei privater LAN-Adresse veröffentlicht er printly.local per mDNS auf der LAN-Schnittstelle. Im selben LAN http://printly.local:8787/login öffnen. Wenn TCP-Port 80 auf der LAN-IP frei ist, leitet http://printly.local direkt zum Login weiter. Andernfalls bleibt der vorhandene Dienst unangetastet. Bei mDNS-Problemen die LAN-IP mit Port 8787 verwenden. Kein mDNS-Relay zwischen Kunden- und Verwaltungsnetz aktivieren. Im Kunden-WLAN bleibt http://printly.local dem Kundenportal zugeordnet.
