# Twitch Chat & Channel Points Control für Home Assistant

Custom Home-Assistant-Integration, die sich mit Twitch-Chat und Twitch
Channel-Point-Redemptions verbindet und dafür Events auf dem Home-Assistant
Event-Bus feuert. Damit lassen sich ganz normale HA-Automatisierungen bauen,
die auf Chat-Befehle oder eingelöste Kanalpunkte-Belohnungen reagieren –
z. B. "!licht an" im Chat schaltet ein Licht, oder das Einlösen der Belohnung
"Werf Popcorn" löst eine Szene aus.

## Features

- Verbindung zum Twitch-Chat per IRC-over-WebSocket (kein externer Bot nötig)
- Verbindung zu Twitch EventSub per WebSocket für Channel-Point-Redemptions
  (kein öffentlich erreichbarer Webhook-Endpunkt nötig)
- Feuert HA-Events:
  - `twitch_chat_control_command` – bei Chat-Nachrichten mit Befehlspräfix (z. B. `!licht an`)
  - `twitch_chat_control_message` – bei jeder Chat-Nachricht
  - `twitch_chat_control_reward_redeemed` – bei jeder Kanalpunkte-Einlösung
- Service `twitch_chat_control.send_message`, um Nachrichten zurück in den Chat zu senden
- Automatischer Token-Refresh im Hintergrund
- Setup komplett über die HA-UI (Device-Code-Flow, kein Redirect-URI nötig)

## Installation

### Über HACS (empfohlen)

1. HACS → Integrationen → Menü (⋮) → "Benutzerdefinierte Repositories"
2. Dieses Repository als "Integration" hinzufügen
3. "Twitch Chat & Channel Points Control" installieren
4. Home Assistant neu starten

### Manuell

Den Ordner `custom_components/twitch_chat_control` in das
`custom_components`-Verzeichnis deiner HA-Konfiguration kopieren und Home
Assistant neu starten.

## Twitch-App einrichten

1. Auf https://dev.twitch.tv/console/apps eine neue Anwendung anlegen
2. Als **OAuth Redirect URL** kann ein beliebiger Platzhalter eingetragen
   werden (z. B. `https://localhost`), da der Device-Code-Flow keinen
   Redirect verwendet
3. **Category**: z. B. "Application Integration"
4. **Client Type**:
   - "Public" → kein Client Secret nötig (empfohlen, einfacher)
   - "Confidential" → Client Secret wird beim Refresh mitgesendet
5. Client-ID (und ggf. Secret) notieren

## Einrichtung in Home Assistant

1. Einstellungen → Geräte & Dienste → Integration hinzufügen → "Twitch Chat & Channel Points Control"
2. Client-ID, optional Client-Secret und den Login-Namen deines Kanals eingeben
3. Home Assistant zeigt einen Code und einen Link (twitch.tv/activate) an –
   diesen im Browser öffnen und den Code eingeben, um den Zugriff zu erlauben
   (mit dem Account, der Chat-Bot **und** Broadcaster ist – i. d. R. dein
   eigener Streamer-Account)
4. Nach der Bestätigung wird die Integration automatisch fertig eingerichtet

Über die Optionen der Integration lässt sich das Chat-Befehlspräfix ändern
(Standard: `!`).

## Beispiel-Automatisierungen

### Chat-Befehl schaltet ein Licht

```yaml
alias: "Twitch: Licht per Chat-Befehl"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: licht
condition: []
action:
  - choose:
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.args[0] | default('') == 'an' }}"
        sequence:
          - action: light.turn_on
            target:
              entity_id: light.wohnzimmer
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.args[0] | default('') == 'aus' }}"
        sequence:
          - action: light.turn_off
            target:
              entity_id: light.wohnzimmer
mode: queued
```

Im Chat schreibt der Zuschauer dann z. B. `!licht an` oder `!licht aus`.

### Channel-Points-Belohnung löst eine Szene aus

```yaml
alias: "Twitch: Belohnung 'Chaos-Modus' aktiviert Szene"
trigger:
  - platform: event
    event_type: twitch_chat_control_reward_redeemed
    event_data:
      reward_title: "Chaos-Modus"
condition: []
action:
  - action: scene.turn_on
    target:
      entity_id: scene.chaos_modus
  - action: twitch_chat_control.send_message
    data:
      message: "{{ trigger.event.data.user }} hat den Chaos-Modus aktiviert! 🎉"
mode: queued
```

### Alle verfügbaren Event-Daten

`twitch_chat_control_command` / `twitch_chat_control_message`:

```yaml
user: DisplayName
user_login: displayname
user_id: "12345678"
message: "!licht an"
command: licht        # nur bei _command
args: ["an"]           # nur bei _command
entry_id: "..."
```

`twitch_chat_control_reward_redeemed`:

```yaml
user: DisplayName
user_login: displayname
user_id: "12345678"
reward_id: "..."
reward_title: "Chaos-Modus"
reward_cost: 500
user_input: ""          # Freitext, falls die Belohnung eine Eingabe erfordert
status: unfulfilled
redeemed_at: "2026-08-02T12:34:56Z"
entry_id: "..."
```

## Hinweise

- Es wird nur der Chat-Account/Broadcaster-Account benötigt, mit dem der
  Device-Code-Flow bestätigt wird; ein separater Bot-Account ist nicht
  zwingend erforderlich, kann aber verwendet werden, sofern dieser auch
  Broadcaster-Rechte für die Channel-Points-Abfrage hat.
- Angeforderte Scopes: `chat:read chat:edit channel:read:redemptions`
- Bei abgelaufenem Refresh-Token (z. B. nach Passwort-Änderung oder
  Widerruf des App-Zugriffs bei Twitch) muss die Integration einmal neu
  autorisiert werden (Reauth über die HA-UI).
