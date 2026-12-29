<h1 align="center">
<br>
<img src="https://raw.githubusercontent.com/Cenvora/ha-veeam-br/main/custom_components/veeam_br/brand/logo.png"
     alt="Veeam Logo"
     height="100">
<br>
<br>
Veeam Backup & Replication Integration for Home Assistant
</h1>

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Cenvora&repository=ha-veeam-br&category=integration)

A Home Assistant custom integration that monitors Veeam Backup & Replication servers. This integration provides real-time monitoring of backup jobs and their status directly in Home Assistant. 

This project is an independent, open source project. It is not affiliated with, endorsed by, or sponsored by Veeam Software.

## Features

- 🔧 **UI Configuration Flow**: Easy setup through Home Assistant's UI
- 🔎 **API Version Auto-Detection**: Finds the newest REST API revision your server serves
- 📊 **Job Monitoring**: Track all backup jobs and their current status
- 🔄 **Automatic Updates**: Polls the Veeam server every 60 seconds
- 🎨 **Dynamic Icons**: Visual indicators based on job status (success, running, failed, warning)
- 📱 **Rich Attributes**: Detailed information including last run, next run, and job type
- 🔀 **High Availability**: Monitor a clustered server and automate switchover or failover
- 🛡️ **Malware Detection**: Malware events as sensors and bus events; infected and suspicious objects on VBR 13.1
- 🔐 **Four-Eyes Approvals and Appliance Events**: Pending approval requests and Veeam Software Appliance events on VBR 13.2

## Requirements

- Home Assistant 2026.11 or newer
- Veeam Backup & Replication server with the REST API enabled, on a supported license
  (see [Licensing](#licensing))

### Supported API Versions

The **API Version** option selects the REST API revision used against your server. It
defaults to **Automatic**, which probes the server and picks the newest revision it serves, so you
do not need to know your VBR build. Pick a specific revision to pin it instead.

Detection works by asking the server which Swagger documents it publishes — Veeam's REST API
has no endpoint that reports its own supported versions, and
[Veeam's guidance](https://community.veeam.com/discussion-boards-66/for-veeam-backup-and-replication-rest-apis-x-api-version-header-for-example-1-3-rev1-can-be-obtained-from-a-rest-api-13741)
is that the caller chooses one. If the Swagger endpoints are unreachable or disabled,
detection is skipped and the newest supported revision is used; select a revision manually if
that is wrong for your server.

*Automatic* is stored as a standing preference, not resolved away: it is re-evaluated on every
startup and reload. Upgrading VBR, or updating `veeam-br` to a release that adds a newer
revision, moves the entry onto the newer revision by itself — no reconfiguration needed. Pick a
specific revision instead if you want it pinned.

> [!NOTE]
> A newer revision can rename enum values and add fields. That is the trade for automatic
> upgrades: if a revision ever changes something this integration reads, *Automatic* will adopt it on
> the next restart. Pin a version if you would rather adopt those changes deliberately. The
> resolved revision is logged at startup and shown in the diagnostics download.

| VBR Version | API Version | Notes |
| ----------- | ----------- | ----- |
| 13.2.0.193  | `1.3-rev3`  | Default |
| 13.1.0.411  | `1.3-rev2`  | |
| 13.0.1.180  | `1.3-rev1`  | |
| 13.0.0.4967 | `1.3-rev0`  | |
| 12.3.1.1139 | `1.2-rev1`  | |

Older VBR releases are not supported. The list is discovered at runtime from the installed
[veeam-br](https://github.com/Cenvora/veeam-br) library, so it reflects whichever revisions
that version ships (`1.3-rev3` requires veeam-br 0.6.0 or newer).

## Installation
### Marketplace (Recommended)

Home Assistant 2026.11 and newer has the Marketplace built in, under **Settings > Marketplace**
(it replaces HACS and uses the same catalog), so updates show up like any other.

* Open ha-veeam-br in your Marketplace with this button:

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Cenvora&repository=ha-veeam-br&category=integration)

> [!NOTE]
> If the button above doesn't work, add `https://github.com/Cenvora/ha-veeam-br` as a custom repository of type Integration in **Settings > Marketplace**.

* Click install on the `Veeam Backup & Replication` integration.
* Restart Home Assistant.
* Set it up with this button, or under **Settings > Devices & services > Add integration**:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=veeam_br)

<details><summary>Manual Install</summary>

* Copy the `custom_components/veeam_br` folder from the [latest release](https://github.com/Cenvora/ha-veeam-br/releases/latest) to the [`custom_components` folder](https://developers.home-assistant.io/docs/creating_integration_file_structure/#where-home-assistant-looks-for-integrations) in your config directory.
* Restart Home Assistant.
</details>

## Configuration

### Configuration Parameters

The integration supports the following configuration options:

#### Required Parameters
- **Host**: Your Veeam Backup & Replication server hostname or IP address
- **Port**: REST API port (default: 443). Veeam B&R 13.1 and newer serve the REST API on
  443; use 9419 for older releases
- **Username**: Account with administrator privileges on the Veeam server
- **Password**: Password for the specified user account

#### Optional Parameters
- **Verify SSL**: Enable/disable SSL certificate verification (default: enabled)
  - Disable only if using self-signed certificates in a trusted environment
- **Follow redirects**: Let the server redirect requests (default: disabled). veeam-br
  refuses HTTP redirects unless you enable this
- **Remove the response size limit**: Lift the cap on each response body (default: disabled).
  veeam-br rejects any response larger than 16 MiB with a transport error unless you enable this
- **API Version**: REST API revision to use. Defaults to *Automatic*, which detects the newest
  revision the server serves (configured via integration options)

### Via UI (Recommended)

1. Go to **Settings** → **Devices & Services**
2. Click **+ Add Integration**
3. Search for "Veeam Backup & Replication"
4. Enter your Veeam server details:
   - **Host**: Your Veeam server hostname or IP address
   - **Port**: REST API port (default: 443, or 9419 on releases before 13.1)
   - **Username**: Veeam server username
   - **Password**: Veeam server password
   - **Verify SSL**: Whether to verify SSL certificates (recommended: enabled)
   - **Follow redirects** and **Remove the response size limit**: leave both off unless your
     setup needs them (see Optional Parameters)
5. Click **Submit**

### Reconfiguration

To update the integration settings:

1. Go to **Settings** → **Devices & Services**
2. Find the **Veeam Backup & Replication** integration
3. Click the three dots menu (⋮) and select **Reconfigure**
4. Update any settings as needed
5. Click **Submit**

### Re-authentication

If credentials expire or change:

1. Home Assistant will automatically prompt for re-authentication
2. Enter the new **Username** and **Password**
3. Click **Submit**

The integration will reconnect without losing any device or entity configurations.

## Data Updates

The integration polls the Veeam Backup & Replication server every **60 seconds** to retrieve:
- Job status and statistics
- Repository information and capacity
- Server information and health status
- License details and expiration dates

**Update Behavior:**
- **New jobs/repositories**: Automatically detected and added as new devices
- **Status changes**: Reflected within the next polling cycle (60 seconds)
- **Failed connections**: Integration marks entities as unavailable and logs the error
- **Connection recovery**: Entities automatically become available when connection restored

## Entities

The integration creates devices for each monitored object (jobs, repositories, server, license), with multiple sensor entities per device.

### Device and entity names

Every device is named `VBR <kind> <name>` — *VBR Job Nightly VMs*, *VBR Server vbr01*,
*VBR License vbr01*, *VBR SOBR …*, *VBR Proxy …*, *VBR WAN Accelerator …*, *VBR HA Cluster …*,
*VBR Security vbr01*.
The kind is left out when the name already says it, so *Default Backup Repository* becomes
*VBR Default Backup Repository*. Entity names follow the device, so a new install gets entity
IDs such as `sensor.vbr_job_nightly_vms_last_result` and
`binary_sensor.vbr_default_backup_repository_online`. The VB365 integration names its devices
by the same rule with a `VB365` prefix, so the two never collide.

The prefix keeps this integration's entities together and apart from the Veeam Backup for
Microsoft 365 integration, whose devices start with `VB365 `. Without it, a *Default Backup
Repository* on each server produced colliding IDs, and Home Assistant suffixed one set with
`_2`.

> [!NOTE]
> Entities that already exist keep their entity IDs — Home Assistant stores them in the entity
> registry, and renaming them would break automations and dashboards. Only the friendly names
> change. To move an existing install onto the new IDs, open **Settings → Devices & services →
> Entities**, select the Veeam entities, and choose **Recreate entity IDs** (or rename them one
> by one), then update anything that referenced the old IDs.

### Job Devices

Each backup job creates a device with the following sensors:

- **Status Sensor**: `sensor.vbr_job_<job_name>_status`
  - State: What the job is doing (`Running`, `Inactive`, `Disabled`) — the pass/fail
    outcome of the last run is on the **Last Result** sensor, not here
- **Type Sensor**: `sensor.vbr_job_<job_name>_type`
  - State: Type of backup job
- **Target Sensor**: `sensor.vbr_job_<job_name>_target` (diagnostic)
  - State: Where the job writes to. API `1.3-rev2` names the target for every job type; on
    earlier API versions this is the backup repository. `target_source` says which
    (`target` or `repository`); `repository_name` and `repository_id` are attributes
- **Last Run Sensor**: `sensor.vbr_job_<job_name>_last_run`
  - State: Timestamp of the last job execution
- **Next Run Sensor**: `sensor.vbr_job_<job_name>_next_run`
  - State: Timestamp of the next scheduled run

### Other Devices

The integration also creates devices for:
- **Repositories**: Each repository device has sensors for type, capacity, free space, used space, online status, etc., and a rescan button. On Veeam B&R 13.2 (API `1.3-rev3`) the **Immutable** sensor also carries the repository's `immutability_mode` where the server reports one.
- **Scale-Out Backup Repositories (SOBRs)**: Each SOBR device has sensors for description, extent count, and buttons for each extent to enable/disable sealed mode and maintenance mode.
- **Server**: Server device has sensors for build version, platform, database info, etc. On
  Veeam B&R 13.1 (API `1.3-rev2`) it also counts backup moves and copies awaiting a decision;
  see [Move/Copy Sessions Awaiting Action](#movecopy-sessions-awaiting-action). It also counts
  connected recovery appliances; see [Recovery Appliances](#recovery-appliances).
- **License**: License device has sensors for status, edition, expiration dates, and — on
  instance-based licences — instances licensed, instances used and percentage used, with the
  per-workload-type breakdown as attributes.
- **Backup Proxies**: each proxy device has online, enabled and out-of-date sensors, a type
  sensor carrying its host as an attribute, and enable/disable buttons for taking a proxy out
  of service during maintenance.
- **WAN Accelerators**: cache size, with the cache folder, traffic port, stream count and
  high-bandwidth mode as attributes.
- **High Availability Cluster**: on a clustered Veeam B&R 13.1 server (API `1.3-rev2`), a
  cluster device with online and failover-in-progress sensors, cluster endpoint and last-online
  diagnostics, per-node replication state, Patroni role and replication lag, plus switchover
  and failover buttons. See [High Availability](#high-availability) below.
- **Security**: malware events on every API version, and on Veeam B&R 13.1 (API `1.3-rev2`)
  the objects currently marked infected or suspicious. See
  [Malware Detection](#malware-detection) below. It also carries the
  [Security & Compliance Analyzer](#security--compliance-analyzer), and on Veeam B&R 13.2
  (API `1.3-rev3`) [four-eyes approvals and appliance events](#four-eyes-approvals-and-appliance-events).

## Malware Detection

Every server gets a **Security** device fed by Veeam's malware detection: inline and YARA
scans, antivirus scans, and events marked by an external tool or by hand.

| Entity | API version | Notes |
| ------ | ----------- | ----- |
| Last Malware Event | all | When the latest event was detected; machine, severity, type, engine and state as attributes (the details text is on the `veeam_br_malware_event` event only) |
| Malware Events (24h) | all | Events created in the last 24 hours, with a `by_severity` breakdown |
| Infected Objects | `1.3-rev2` | Backed-up objects currently marked infected |
| Suspicious Objects | `1.3-rev2` | Backed-up objects currently marked suspicious |
| Malware Detected | `1.3-rev2` | Problem while any object is infected or suspicious; the 25 most recently detected in `objects` |

On `1.2-rev1` and `1.3-rev0` the 24-hour window is by detection time, since those revisions
cannot filter events on when they were recorded.

The account the integration signs in with needs a role that can read malware events, such as
Backup Viewer or Security Administrator. Without it the Security entities are unavailable and
**Health OK** reports a problem; everything else carries on.

### The `veeam_br_malware_event` event

Each event first seen after startup is also fired on the Home Assistant bus, so an automation
can react to it without polling a sensor. Events already there when Home Assistant starts are
not fired again. The data carries `entry_id`, `id`, `type`, `severity`, `state`, `source`,
`machine`, `backup_object_id`, `detection_time`, `creation_time`, `details`, `engine` and
`created_by`.

```yaml
automation:
  - alias: "Veeam malware event"
    trigger:
      - platform: event
        event_type: veeam_br_malware_event
        event_data:
          severity: Infected
    action:
      - service: notify.notify
        data:
          title: "Malware detected on {{ trigger.event.data.machine }}"
          message: >
            {{ trigger.event.data.type }} by {{ trigger.event.data.engine }}:
            {{ trigger.event.data.details }}
```

## Security & Compliance Analyzer

Veeam's Security & Compliance Analyzer checks the backup server against Veeam's security
best practices: immutable backups, multi-factor authentication, encryption and the rest. Every
API version has it, and its results go on the **Security** device.

| Entity | Notes |
| ------ | ----- |
| Best Practice Violations | How many checks are in violation; `violating` lists them with any note, `by_status` counts every status, and on API `1.3-rev3` each check also has its `group` and `type`, with violations counted per group in `by_group` |
| Best Practices | Problem while any check is in violation |
| Last Analyzer Run | When the last run finished, or started if one is running; state, result, message and who started it as attributes |
| Run Security Analyzer | Starts a run now instead of waiting for the schedule; unavailable while one is running |

A check that falls into violation after Home Assistant starts fires a
`veeam_br_best_practice_violation` event, with `entry_id`, `id`, `name` and `note`. A new run
that finds the same violations again does not fire it again. A check that is fixed and later
violated again does.

The server shows these only to the **Backup Administrator** and **Security Administrator**
roles. With any other role, these entities are not created, and after one refused request
(logged once) the integration stops asking until it is reloaded. That is not reported as a
failure.

```yaml
automation:
  - alias: "Veeam best practice violated"
    trigger:
      - platform: event
        event_type: veeam_br_best_practice_violation
    action:
      - service: notify.notify
        data:
          title: "Veeam security best practice violated"
          message: "{{ trigger.event.data.name }}"
```

## Four-Eyes Approvals and Appliance Events

Veeam B&R 13.2 (API `1.3-rev3`) adds two feeds to the **Security** device.

| Entity | Notes |
| ------ | ----- |
| Pending Approvals | Four-eyes authorization requests waiting for a second administrator; the 25 closest to expiring in `requests`, with each one's name and expiry (who asked and why are on the [`veeam_br_approval_requested`](#four-eyes-approvals-and-appliance-events) event only) |
| Approval Pending | On while any request is waiting; `requests` lists their names |
| Last Appliance Event | When the latest Veeam Software Appliance event was created; its severity as an attribute (what happened and who caused it are on the [`veeam_br_appliance_event`](#four-eyes-approvals-and-appliance-events) event only, as entity attributes are readable by every Home Assistant user). Looks past the last day at startup, so it keeps its value through a quiet day or a restart |
| Appliance Events (24h) | Appliance events created in the last 24 hours, with a `by_severity` breakdown |

Appliance events come from Veeam Software, Infrastructure and Hardened Appliances: sign-in
attempts and account locks, changes made by the security officer, storage alerts. A Windows
backup server reports them only for the Infrastructure or Hardened Appliances it manages, so on
Windows the two appliance sensors appear once the server has reported an event.

Each request or appliance event first seen after Home Assistant starts is also fired on the bus,
as `veeam_br_approval_requested` (`entry_id`, `id`, `name`, `description`, `state`,
`created_by`, `creation_time`, `expiration_time`) or `veeam_br_appliance_event` (`entry_id`,
`id`, `name`, `description`, `severity`, `created_by`, `creation_time`, `received_time`).
Ones already there at startup are not fired again.

As with the analyzer, the server shows both feeds to the **Backup Administrator** and **Security
Administrator** roles only. With any other role these entities are not created, and after one
refused request (logged once) the integration stops asking until it is reloaded.

```yaml
automation:
  - alias: "Veeam approval requested"
    trigger:
      - platform: event
        event_type: veeam_br_approval_requested
    action:
      - service: notify.notify
        data:
          title: "Veeam needs a second approval"
          message: >
            {{ trigger.event.data.name }} requested by {{ trigger.event.data.created_by }},
            expires {{ trigger.event.data.expiration_time }}
```

## Move/Copy Sessions Awaiting Action

On Veeam B&R 13.1 (API `1.3-rev2`), a backup move or copy that fails part-way waits for a
decision: retry it, detach what failed, or stop and undo it. The **Server** device's
**Move/Copy Sessions Awaiting Action** sensor counts them. Its `sessions` attribute lists them
longest-waiting first: ID, name, type, job, when it started, progress, and Veeam's message.

The server shows these only to the **Backup Administrator** role. With any other role the
sensor is not created, and after one refused request (logged once) the integration stops
asking until it is reloaded. That is not reported as a failure.

### The `veeam_br.manage_move_copy_session` action

| Field | Value |
| ----- | ----- |
| `config_entry_id` | The server |
| `session_id` | From the `sessions` attribute, or the event below |
| `action` | `retry`, `forget_failed` (detach failed) or `stop_and_undo` |

The server carries the action out in a new session. The action's response gives its
`session_id` and `state`.

### The `veeam_br_move_copy_action_required` event

A session that starts waiting after Home Assistant starts is also fired on the bus, with the
same fields as the `sessions` attribute plus `entry_id`. Sessions already waiting at startup
are not fired again.

```yaml
automation:
  - alias: "Veeam move/copy needs a decision"
    trigger:
      - platform: event
        event_type: veeam_br_move_copy_action_required
    action:
      - service: notify.mobile_app_phone
        data:
          title: "{{ trigger.event.data.name }} needs a decision"
          message: "{{ trigger.event.data.job_name }}: {{ trigger.event.data.message }}"
          data:
            actions:
              - action: "VEEAM_RETRY_{{ trigger.event.data.id }}"
                title: Retry
      - wait_for_trigger:
          - platform: event
            event_type: mobile_app_notification_action
            event_data:
              action: "VEEAM_RETRY_{{ trigger.event.data.id }}"
        timeout: "12:00:00"
        continue_on_timeout: false
      - service: veeam_br.manage_move_copy_session
        data:
          config_entry_id: "{{ trigger.event.data.entry_id }}"
          session_id: "{{ trigger.event.data.id }}"
          action: retry
```

## Recovery Appliances

A recovery appliance is a machine booted from Veeam Recovery Media that connects to the
backup server to restore from it, usually for a bare-metal recovery. On Veeam B&R 13.1 (API
`1.3-rev2`) the **Server** device's **Recovery Appliances Connected** sensor counts them.

| Attribute | Meaning |
| --------- | ------- |
| `disconnected` | Appliances the server still knows but that are no longer connected |
| `unverified` | Connected appliances not yet verified on the backup server |
| `appliances` | Each one, connected first, then by last contact: host, verified, endpoint, addresses, agent version, platform, connected since, last contact |

The verification phrase each appliance shows is left out on purpose. It is how an
administrator confirms that an appliance is the machine in front of them, and does not belong
in Home Assistant's history.

When an appliance connects after Home Assistant starts, a `veeam_br_recovery_appliance_connected`
event fires with the same fields plus `entry_id`. It fires again if the appliance disconnects and
reconnects. On most servers this is rare, so it is worth a notification:

```yaml
automation:
  - alias: "Veeam recovery appliance connected"
    trigger:
      - platform: event
        event_type: veeam_br_recovery_appliance_connected
    action:
      - service: notify.notify
        data:
          title: "Recovery appliance connected to Veeam"
          message: >
            {{ trigger.event.data.host }} ({{ trigger.event.data.endpoint }}),
            {{ 'verified' if trigger.event.data.verified else 'NOT verified' }}
```

## High Availability

Veeam B&R 13.1 exposes its High Availability cluster over the REST API. Select the
`1.3-rev2` API version and, if the server is clustered, a **High Availability Cluster**
device appears. Servers that are not clustered get no cluster device and no extra polling.

### Entities

| Entity | Notes |
| ------ | ----- |
| Online | Connectivity of the cluster as a whole |
| Failover In Progress | Use this to gate automations, not just to observe |
| Maintenance In Progress | Diagnostic |
| Last Online | Diagnostic timestamp |
| Cluster Endpoint | Diagnostic; DNS name, cross-subnet mode and endpoint migration as attributes |
| Primary / Secondary Node State | Patroni state, e.g. `Running`, `Streaming`, `Crashed` |
| Primary / Secondary Node Role | `Leader`, `Replica`, `Standby leader`, `Sync standby` (the API identifier is in `raw_value`) |
| Primary / Secondary Node Lag | Replication lag in MB |

### Switchover vs failover

- **Switchover** is the planned, graceful role swap. It is the operation to automate, and it
  keeps Veeam's replication-lag check in force, so the server refuses to promote a badly
  lagging secondary.
- **Failover** promotes the secondary without waiting for the primary. It is for when the
  primary is already gone.

Home Assistant buttons fire immediately with no confirmation step, so the **Failover** entity
is **disabled by default** — enable it deliberately if you intend to automate it. Both buttons
report unavailable while a failover or endpoint migration is already running.

> [!WARNING]
> Both operations move the active role of your backup infrastructure. Treat these buttons as
> you would a power switch on the server itself, and prefer triggering switchover from an
> automation with its own conditions over exposing the button on a dashboard.

### Example: alert on an unplanned failover

```yaml
automation:
  - alias: "Veeam HA failover started"
    trigger:
      - platform: state
        entity_id: binary_sensor.vbr_ha_cluster_vbr01_failover_in_progress
        to: "on"
    action:
      - service: notify.notify
        data:
          title: "Veeam HA failover in progress"
          message: >
            Secondary node lag was
            {{ states('sensor.vbr_ha_cluster_vbr01_secondary_node_lag') }} MB.
```

## Automation Blueprints

Ready-made automations for the entities this integration creates. Each one asks you to pick
the entities to watch and what to do about it — a notification, a script, anything Home
Assistant can run — so they work with whatever notifier you already use.

Click **Import blueprint**, then create automations from it under
**Settings → Automations & scenes → Blueprints**.

> [!NOTE]
> Blueprints are not installed by the Marketplace — Home Assistant has no mechanism for an integration to
> ship them, and the Marketplace has no blueprint category. The import links below fetch them from this
> repository directly.

### Backup job failed

Notifies when a job's **Last Result** turns Failed (optionally Warning too).

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fjob_failed.yaml)

<sub>Source: [`job_failed.yaml`](blueprints/automation/veeam_br/job_failed.yaml)</sub>

### Repository running out of space

Fires when a repository crosses a used-space threshold, with an optional recovery notification.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Frepository_space_low.yaml)

<sub>Source: [`repository_space_low.yaml`](blueprints/automation/veeam_br/repository_space_low.yaml)</sub>

### HA cluster failover or outage

Fires when a High Availability cluster starts failing over or stops reporting itself online.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fha_cluster_failover.yaml)

<sub>Source: [`ha_cluster_failover.yaml`](blueprints/automation/veeam_br/ha_cluster_failover.yaml)</sub>

### License expiring soon

Daily reminder once a license or support contract is within N days of expiring.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Flicense_expiring.yaml)

<sub>Source: [`license_expiring.yaml`](blueprints/automation/veeam_br/license_expiring.yaml)</sub>

### Daily backup summary

One digest a day: how many jobs succeeded, warned or failed, and which need attention.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fdaily_backup_summary.yaml)

<sub>Source: [`daily_backup_summary.yaml`](blueprints/automation/veeam_br/daily_backup_summary.yaml)</sub>

### Backup proxy offline

Fires when a proxy stays offline, and optionally when it returns. Can ignore proxies you have deliberately disabled.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fproxy_offline.yaml)

<sub>Source: [`proxy_offline.yaml`](blueprints/automation/veeam_br/proxy_offline.yaml)</sub>

### Malware detected

Fires on each new [malware event](#the-veeam_br_malware_event-event), telling infected from suspicious. Choose which severities notify; false positives are skipped by default.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fmalware_detected.yaml)

<sub>Source: [`malware_detected.yaml`](blueprints/automation/veeam_br/malware_detected.yaml)</sub>

### Security best practice violated

Fires when the [Security & Compliance Analyzer](#security--compliance-analyzer) finds a best practice newly in violation.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fbest_practice_violation.yaml)

<sub>Source: [`best_practice_violation.yaml`](blueprints/automation/veeam_br/best_practice_violation.yaml)</sub>

### Recovery appliance connected

Fires when a machine booted from Veeam Recovery Media connects to the server, and says whether it is verified. Needs `1.3-rev2`.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Frecovery_appliance_connected.yaml)

<sub>Source: [`recovery_appliance_connected.yaml`](blueprints/automation/veeam_br/recovery_appliance_connected.yaml)</sub>

### Move/copy needs a decision

Fires when a backup move or copy stops to wait for a retry, detach or undo. Hands your action the `entry_id` and `session_id` that [`veeam_br.manage_move_copy_session`](#the-veeam_brmanage_move_copy_session-action) needs. Needs `1.3-rev2`.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fmove_copy_action_required.yaml)

<sub>Source: [`move_copy_action_required.yaml`](blueprints/automation/veeam_br/move_copy_action_required.yaml)</sub>

### Four-eyes approval requested

Fires when an operation waits for a second administrator's [four-eyes approval](#four-eyes-approvals-and-appliance-events), with who asked and when the request expires. Needs `1.3-rev3`.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fapproval_requested.yaml)

<sub>Source: [`approval_requested.yaml`](blueprints/automation/veeam_br/approval_requested.yaml)</sub>

### Software Appliance event

Fires on each new [Veeam Software Appliance event](#four-eyes-approvals-and-appliance-events); Warning only by default. Needs `1.3-rev3`.

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2FCenvora%2Fha-veeam-br%2Fmain%2Fblueprints%2Fautomation%2Fveeam_br%2Fappliance_event.yaml)

<sub>Source: [`appliance_event.yaml`](blueprints/automation/veeam_br/appliance_event.yaml)</sub>

The six above react to the integration's bus events rather than to an entity, so there is
nothing to pick; each can be limited to one Veeam server when you run several.

### A note on which sensor to pick

For job automations, use the **Last Result** sensor, not **Status**. Status reports what the
job is doing (`Running`, `Inactive`, `Disabled`); the pass/fail outcome of the last run is on
Last Result (`Success`, `Warning`, `Failed`, `No result`). An automation keyed on Status would never
see a failure.

## Example Automations

### Notify on Backup Failure

```yaml
automation:
  - alias: "Notify on Veeam Backup Failure"
    trigger:
      - platform: state
        entity_id: sensor.vbr_job_my_backup_job_last_result
        to: "Failed"
    action:
      - service: notify.notify
        data:
          title: "Veeam Backup Failed"
          message: "Backup job {{ trigger.to_state.name | replace(' Last Result', '') }} has failed!"
```

### Daily Backup Status Report

```yaml
automation:
  - alias: "Daily Veeam Status Report"
    trigger:
      - platform: time
        at: "08:00:00"
    action:
      - service: notify.notify
        data:
          title: "Veeam Backup Status"
          message: >
            {% set ns = namespace(jobs=[]) %}
            {% for sensor in states.sensor %}
              {% if sensor.entity_id.endswith('_last_result') and device_attr(sensor.entity_id, 'manufacturer') == 'Veeam' and device_attr(sensor.entity_id, 'model') == 'Backup Job' %}
                {% set ns.jobs = ns.jobs + [sensor.name | replace(' Last Result', '') ~ ': ' ~ sensor.state] %}
              {% endif %}
            {% endfor %}
            {{ ns.jobs | join('\n') if ns.jobs else 'No Veeam backup jobs found.' }}
```

## Removal

To remove the integration from Home Assistant:

1. Go to **Settings** → **Devices & Services**
2. Find the **Veeam Backup & Replication** integration
3. Click the three dots menu (⋮) and select **Delete**
4. Confirm the deletion

All devices and entities associated with this integration will be removed.

## Troubleshooting

### Connection Issues

**Problem**: Integration fails to connect to Veeam server

**Solutions**:
- Verify the Veeam server is running and accessible from Home Assistant
- Check that the REST API is enabled on the Veeam server
- Confirm the hostname/IP and port are correct — 443 on Veeam B&R 13.1 and newer, 9419 on
  older releases. If you get the port wrong, the setup form checks the other one and tells
  you which it found
- Ensure firewall rules allow traffic on the REST API port (443, or 9419 on older releases)
- Try disabling SSL verification if using self-signed certificates

### Authentication Failures

**Problem**: Invalid credentials error during setup or re-authentication

**Solutions**:
- Verify the username and password are correct
- Ensure the account has administrator privileges on the Veeam server
- Check if account is locked or password has expired
- Try logging in to the Veeam console with the same credentials

### Missing Entities

**Problem**: Some jobs or repositories don't appear as entities

**Solutions**:
- Wait for the next polling cycle (60 seconds)
- Restart Home Assistant to force a full refresh
- Check the Home Assistant logs for API errors
- Verify the jobs/repositories exist in Veeam console

### Entities Unavailable

**Problem**: Entities show as "unavailable"

**Solutions**:
- Check network connectivity to the Veeam server
- Review Home Assistant logs for connection errors
- Verify the Veeam server and REST API are running
- Try re-authenticating the integration

Each endpoint (jobs, repositories, repository states, SOBRs, proxies, …) is fetched on its
own. When one fails, only its entities go unavailable, and they keep their last values and
come back on the next successful poll — nothing is deleted over a failed fetch. The server's
**Health OK** sensor turns off while any endpoint is failing, and lists which in its
`failed_endpoints` attribute; **Connected** turns off only when the server does not answer at
all. Failures are logged once when they start and once when they recover.

A repository whose capacity, free space and online sensors are unavailable while its type and
description are not is missing from Veeam's repository *states* response. The log names it
once, with its type. Its **Immutable** sensor still reports, since that comes from the
repository's configuration.

### Duplicate entities with `_2`

Home Assistant adds `_2` when a new entity's ID is already taken. Two causes:

- **Another integration with a device of the same name.** Veeam Backup for Microsoft 365 also
  creates a *Default Backup Repository*, and both integrations used the bare repository name,
  so their *Online*, *Immutable*, *Type*… entities collided. Devices are now prefixed (`VBR `
  here, `VB365 ` there), which prevents this for new entities; rename or recreate the entity
  IDs of existing ones as described under [Device and entity names](#device-and-entity-names).
- **Two config entries for the same server**, for instance one on port 443 and one on 9419.
  Each creates every entity. The setup flow now refuses a second entry for a host that is
  already configured, and a warning is logged at startup if two exist; remove one of them.

### High API Load

**Problem**: Veeam server experiencing high API load

**Solutions**:
- The integration uses `PARALLEL_UPDATES = 1` to limit concurrent requests
- Polling interval is set to 60 seconds to balance freshness and load
- Consider adjusting via code if needed for very large deployments

## Licensing

This integration is developed and tested against licensed Veeam Backup & Replication
installations (Enterprise, Enterprise Plus, Standard, and evaluation or NFR licenses).

**Community Edition, and servers with no license installed, are not supported.** Entitlements
differ between editions, and some REST API endpoints answer differently or not at all, so
entities can be missing or unreliable in ways that look like integration bugs.

The integration reads the license edition it is already polling for and, if it finds an
unsupported one, raises a warning under **Settings → Repairs** and logs it on every reload.
Nothing is blocked: if the integration works for you on Community Edition, it keeps working.
The warning exists so that unexplained behaviour has an obvious first suspect, and it clears
itself once the server reports a supported license.

A second repair appears when the license is within 30 days of expiring (a warning), and again
once it has expired (an error). Both are checked on every poll and clear on their own once the
server reports a renewed license.

If you report a problem, please include the license edition — the diagnostics download
(⋮ → *Download diagnostics*) contains it, along with the API version and library version, and
no credentials.

## Entity States

### Binary sensors

Online, enabled, out-of-date and similar yes/no readings are `binary_sensor` entities with a
device class, so Home Assistant renders them in words — *Connected* / *Disconnected*,
*OK* / *Problem*, *Running* / *Not running* — rather than as `on` / `off`.

> [!IMPORTANT]
> Before 0.6.0 these were created as `sensor.*` entities and displayed as raw `on`/`off`. On
> upgrade each one is replaced by its `binary_sensor.*` equivalent and the old entity is removed.
> Automations, dashboards and templates referring to the old `sensor.` entity IDs need updating —
> the entity name is unchanged, only the domain moved. Each replacement is logged.


Values that the REST API reports as identifiers are shown as readable labels:
`EnterprisePlus` becomes *Enterprise Plus*, `ProxmoxBackupJob` becomes *Proxmox Backup Job*,
`WinLocal` becomes *Windows (local)*, and `inactive` becomes *Inactive*. Job status is lower
case on API 1.2-rev1 and capitalised on 1.3-rev*, so labels are matched case-insensitively and
render identically whichever server answers.

Every sensor whose state is a label also carries the untouched API value as a `raw_value`
attribute, so automations that need to match exactly have something stable:

```yaml
{{ state_attr('sensor.vbr_job_nightly_vms_last_result', 'raw_value') == 'Failed' }}
```

> [!NOTE]
> This changed in 0.6.0. Templates comparing against raw identifiers — `== 'EnterprisePlus'`,
> `== 'inactive'` — should switch to `raw_value`, or compare case-insensitively against the
> label. The shipped blueprints already compare lower-cased and were unaffected.

## Known Limitations

- **Veeam Community Edition / unlicensed servers**: Not supported. The integration detects
  this and raises a repair warning, but keeps running — see [Licensing](#licensing).
- **API Version Compatibility**: Requires Veeam B&R 12.3 or newer
- **Stale Devices**: A job or repository deleted in Veeam is removed automatically on the next
  poll. If the server reports none of a kind at all — which is indistinguishable from a failed
  fetch — nothing is pruned automatically; use the device's **Delete** button instead.
- **Large Deployments**: Polling 100+ jobs may take several seconds per cycle
- **Real-time Updates**: Changes reflected every 60 seconds, not immediately
- **SSL Certificates**: Self-signed certificates require SSL verification to be disabled
- **Null Values**: Veeam's published API schema declares many properties non-nullable that the
  server nonetheless sends as `null` — `nextRun` for a job that is *Not scheduled*, `hostId` for
  a repository with no host, `instanceLicenseSummary` when it does not apply. The `veeam-br`
  models are generated from that schema, so each null rejects the entire response for that
  endpoint ([#83](https://github.com/Cenvora/ha-veeam-br/issues/83),
  [#82](https://github.com/Cenvora/ha-veeam-br/issues/82)). The integration patches the models
  at startup to read such nulls as absent values.
- **Multiple Servers**: supported, one config entry per server. Devices are named after the
  server they belong to; if two entries point at the *same* server, their job, repository and
  SOBR devices are shared, since those device identifiers come from Veeam's own object IDs.
- **API Version Must Match New Workloads**: the client rejects enum values it does not know, and
  the jobs response is parsed as a whole. If the server returns a job type the selected API
  version predates — a Proxmox VE or Nutanix AHV job on 13.1 read over `1.3-rev1`, for example —
  *all* job entities become unavailable, not just that job. Selecting the API version matching
  your server avoids this.

## Supported Devices & Functions

### Supported Veeam Objects

The integration monitors the following Veeam objects:

- ✅ **Backup Jobs** - All job types (Backup, Replica, Copy, etc.), including the Proxmox VE
  and Nutanix AHV job types added in Veeam B&R 13.1 (requires the `1.3-rev2` API version)
- ✅ **Repositories** - Standard backup repositories
- ✅ **Scale-Out Repositories** - SOBR and extents
- ✅ **Server Information** - Veeam server details
- ✅ **License Information** - License status and expiration
- ✅ **Backup Proxies** - online state, enabled state, out-of-date components, enable/disable
- ✅ **WAN Accelerators** - cache configuration
- ✅ **High Availability Cluster** - cluster state, node roles and replication lag, with
  switchover and failover actions (Veeam B&R 13.1 and the `1.3-rev2` API version)
- ✅ **Move/Copy Sessions Awaiting Action** - count, details, and retry / detach failed /
  stop and undo (Veeam B&R 13.1 and the `1.3-rev2` API version, Backup Administrator role)
- ✅ **Recovery Appliances** - connected Veeam Recovery Media machines, and an event when one
  connects (Veeam B&R 13.1 and the `1.3-rev2` API version)
- ✅ **Security & Compliance Analyzer** - best practice violations, the last run, and
  starting a run (every API version; Backup or Security Administrator role)
- ✅ **Malware Detection** - malware events on every API version; infected and suspicious
  objects on Veeam B&R 13.1 and the `1.3-rev2` API version

### Supported Entities

- **Sensors**: Status, type, timestamps, capacity, statistics
- **Binary Sensors**: Online/offline, connectivity, update available, immutability, capacity
  warnings, proxy state (in the `binary_sensor` domain, so they read as words)
- **Buttons**: Repository rescan, extent maintenance/sealed mode, start/stop/enable/disable job

### Unsupported (Future Enhancements)

- ⏳ Tape libraries and media
- ⏳ Cloud repositories
- ⏳ SureBackup jobs
- ⏳ Instant VM Recovery sessions

## Support

- **Issues**: [GitHub Issues](https://github.com/Cenvora/ha-veeam-br/issues)
- **Documentation**: This README and inline code documentation

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

### Development Setup

To set up the development environment:

```bash
# Install development and test dependencies
pip install ruff ty -r requirements_test.txt
```

### Code Quality

This project uses automated testing and formatting:

- **Ruff**: Code formatting and linting (line length: 100)
- **ty**: Type checking
- **pytest**: Tests, using `pytest-homeassistant-custom-component`
- **HACS Action**: HACS integration validation
- **Hassfest**: Home Assistant manifest validation

Run formatting and checks locally:

```bash
# Format code
ruff format custom_components/

# Run linting
ruff check custom_components/

# Type checking
ty check custom_components/

# Run tests
pytest

# Validate JSON
python -m json.tool custom_components/veeam_br/manifest.json
```

### CI/CD

All pull requests are automatically validated with:
- Python code formatting and linting (Ruff)
- Type checking (ty)
- Tests (pytest)
- HACS validation
- Home Assistant manifest validation (hassfest)
- JSON validation

### Release Process

The version in `manifest.json` is automatically updated when a new release tag is created:

1. Create and push a tag with the format `v*` (e.g., `v1.0.0`, `v0.3.1b3`)
   ```bash
   git tag v1.0.0
   git push origin v1.0.0
   ```
   
   **Note:** Tags should be created from the default branch to ensure consistency.

2. The GitHub Actions workflow automatically:
   - Extracts the version from the tag (removes the `v` prefix)
   - Updates the `version` field in `custom_components/veeam_br/manifest.json`
   - Commits and pushes the change to the default branch

3. The updated manifest.json is now ready for the release

## License

This project is licensed under the terms included in the LICENSE file.

## Credits

This integration uses the [veeam-br](https://github.com/Cenvora/veeam-br) Python library for communication with Veeam Backup & Replication servers. 


## 🤝 Core Contributors
This project is made possible thanks to the efforts of our core contributors:

- [Jonah May](https://github.com/JonahMMay)  
- [Maurice Kevenaar](https://github.com/mkevenaar)  

We’re grateful for their continued support and contributions.
