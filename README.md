# FUTO Backups for Home Assistant

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TASelwyn&repository=hass-futo-backups&category=integration)

A custom integration that shows the status of your [FUTO Backups](https://backups.futo.cloud/) repositories in Home Assistant. Use it to see when backups run and to get an alert when a backup fails or is overdue.

> **Unofficial.** This project is not made, supported or endorsed by FUTO. It uses the same web API as the FUTO Backups site, and that API can change without notice. FUTO Backups is in beta.

## Features
- One device for each backup repository on your account: Immich, the standalone container, desktop apps, restic, and so on. New repositories appear automatically.
- Connect with a read-only FUTO API token (recommended), or sign in with your FUTO account through a device code. You never type your password into Home Assistant.
- Read-only. The integration cannot start, change or delete backups.

### Entities (per repository)
| Entity | Description |
|---|---|
| Last backup | Time the last backup finished |
| Last started | Time the last backup started |
| Last backup status | `complete`, `warn`, `failed`, `cancelled` or `incomplete` |
| Last backup duration | Duration of the last backup |
| Backup size | Size of the data that was backed up |
| Stored size | Size stored at FUTO |
| Object count | Number of stored objects (diagnostic) |
| Backup problem | On if the last backup failed, was cancelled or was incomplete, or if a scheduled backup is overdue |
| Backup running | On while a backup is in progress |
| Schedule paused | Shows if the backup schedule is paused (diagnostic). Shows "unknown" for clients that do not report a schedule, such as Immich (Immich v4 adds this)|

## Installation

### HACS (recommended)
1. Select the button above, or go to HACS > ⋮ > **Custom repositories** and add `https://github.com/TASelwyn/hass-futo-backups` with the type **Integration**.
2. Download **FUTO Backups** and restart Home Assistant.

### Manual
1. Copy `custom_components/futo_backups` to `config/custom_components/futo_backups` on your Home Assistant.
2. Restart Home Assistant.

## Setup
Go to **Settings > Devices & services > Add integration** and select **FUTO Backups**. Then select a connection method.

### API token (recommended)
1. On the FUTO Backups site, open [API tokens](https://backups.futo.cloud/dashboard/api-tokens) and create a token.
2. Set **Backups** to **Read**. This is the scope `repositories:read`. Optional: set **Account** to **Read** (`account:read`). The integration needs it only if your account has no backups yet.
3. Do not give write access. Select an expiry date, or select no expiry.
4. Copy the token (it starts with `fbt_`). FUTO shows it only once.
5. Paste the token into Home Assistant.

An API token is better than a device sign-in:
- It is read-only. A device session has full access to your account.
- It does not link to your Immich connection, so it does not show as an Immich session in FUTO.
- You can see when it was last used, and you can revoke it on the API tokens page.

### Device code
1. Open the link that is shown, check that the code matches, and sign in with your FUTO account.
2. The setup continues automatically after you sign in.

### Change the connection
To change from a device sign-in to an API token, or to replace a token, open the integration and select **⋮ > Reconfigure**. If the old connection was a device sign-in, the integration ends that session at FUTO.

If the token expires or FUTO revokes it, Home Assistant asks you to connect again.

To change the update interval (default 5 minutes, minimum 1 minute), open the integration's options.

## Example: notify when a backup has a problem
```yaml
automation:
  - alias: "FUTO Backups problem"
    triggers:
      - trigger: state
        entity_id: binary_sensor.futo_backups_immich_backup_problem
        to: "on"
        for: { minutes: 5 }
    actions:
      - action: notify.mobile_app_your_phone
        data:
          title: "Backup problem: {{ trigger.to_state.name }}"
          message: "Last status: {{ trigger.to_state.attributes.last_backup_status }}"
```

## How it works
The integration polls `GET https://backups.futo.cloud/api/repository`.

- **API token:** sent as `Authorization: Bearer fbt_...`. FUTO has no endpoint that lets a token revoke itself. When you remove the integration, revoke the token on the API tokens page.
- **Device code:** uses the OIDC device flow of the FUTO Backups API (`/api/auth/oidc/device/authorize` and `/api/auth/oidc/device/token`), the same flow that Immich and the FUTO apps use. When you remove the integration, it logs the session out at FUTO.

Home Assistant stores the token in the config entry (and so in Home Assistant backups).

## License
[MIT](LICENSE)
