# UPS network cards (APC, Eaton and others)

A **UPS** (uninterruptible power supply) keeps a rack alive when the mains drops. Many have a network card that
answers questions over **SNMP**, the usual way to read network kit. Stagewatch can read that card and show, on the
**UPS** card, whether each UPS is on mains or battery, how much battery is left, how long it will last, and how hard
it is working.

Stagewatch is independent. It is not made, approved or supported by APC, Schneider Electric, Eaton or any other
maker. See the [notices](README.md#notices).

> **Test status.** **Not yet tested on a real card.** The readings come from the published layouts of the APC
> (PowerNet), Eaton and standard UPS MIBs (the lists of values a card can give), and have been checked against
> simulated answers only. A card or firmware may leave some readings empty, or use a different number for one of
> them. Compare the card with the UPS's own display before you rely on it. It is not a protection system.

## What Stagewatch does

- **It only reads.** It asks each card for readings (an SNMP GET request) and sends it nothing else. It cannot switch
  an outlet, start a battery test, shut the UPS down or change any setting.
- **Equipment, not air.** Every reading is an Equipment reading. None of them counts towards the site averages, the
  speed of sound or the barometer.
- **Changes are marked as they happen.** While Stagewatch is watching, a UPS going **onto battery** (with the cause
  the UPS gives, such as `blackout`), coming **back on mains**, a battery going **low**, **faulty** or **depleted**, the
  battery **needing replacing**, a **self-test** finishing (passed, failed or with a warning), and a card going
  offline and coming back each add a marker, for example `UPS Rack UPS: on battery (blackout)`. The first reading
  after Stagewatch starts is never marked.
- **Nothing is filled in.** If the card cannot be reached there is a gap, and the UPS shows as offline with its last
  values dimmed. Nothing is guessed for the time it was away.
- **No sound.** Every notice from this card is silent. It appears on screen and in the alarm log, and never sounds.

## What is read

| Group | Readings |
|---|---|
| Identity | Model, name, firmware version (and, on some makes, the maker's name) |
| Status | On mains, on battery, bypass, off, boosting or trimming |
| Battery | Charge in %, runtime remaining, voltage, temperature, how long it has been on battery, battery status, whether the battery needs replacing |
| Input | Voltage and frequency, and the cause of the last transfer to battery |
| Output | Voltage, frequency, load in %, current and power (where the card gives them) |
| Diagnostics | The last self-test result |

The **serial number** is read by the APC list but is never shown, recorded or sent to a dashboard.

A reading the card does not give is left empty and shown as **—**. A value outside a sensible range (for example a
charge over 100 %) is dropped rather than shown. A number the list does not know (such as an unfamiliar status
code) is shown as `unknown (N)`, never guessed. In Admin, the UPS's own card lists the readings the card did not give.

## Which kind of UPS card

Pick the **Make** when you add a UPS:

| Make | Reads | Use it for |
|---|---|---|
| **Find out** (the default) | Tries the standard UPS MIB first, then APC's | When you are not sure |
| **APC (Smart-UPS network card)** | APC's PowerNet MIB | APC Smart-UPS with a network management card (for example an AP9630) |
| **Eaton** | Eaton's own values first, then the standard UPS MIB | Eaton UPS with a network card (for example a ConnectUPS) |
| **Other make (standard UPS MIB)** | The standard UPS MIB (RFC 1628) | Most other makes |

All of them fill the same readings, so the card looks the same whichever make it is.

Check the UPS maker's own list to be sure a network card fits your model. Stagewatch cannot tell you that. Give the
card a **fixed address** and put it on the same network as Stagewatch.

## SNMP versions and security

Stagewatch can use **SNMP v1, v2c or v3**.

- **v1 and v2c** use a **community string**, a shared word that works like a password. It travels across the
  network **as plain text**. Use a **read-only** community string, not the card's read-write one, and keep the card on
  a private show network.
- **v3** has a user name and can check who is asking (**authentication**) and scramble the traffic
  (**encryption**). Authentication can be SHA, SHA-224, SHA-256, SHA-384, SHA-512 or MD5. Encryption can be AES-128,
  AES-192, AES-256 or DES. Each key needs **8 characters or more**. Encryption needs authentication. Use v3 if the
  card supports it. An old card may only offer v1 or v2c, or only the older MD5 and DES choices.
- The default community string is `public`. Change it on the card, and in Stagewatch, if the card allows it.
- The community string and the v3 keys are stored **as plain text in the config file**, like the Wi-Fi password. They
  are **never shown back** in Admin (only "set"), never sent to a dashboard and left out of the diagnostics download.
  Leave a secret box empty in Admin to keep the saved one. **Clear saved secrets** removes them.
- Stagewatch only talks to **private network addresses**. See below.

## Set up

1. Put the UPS card on your network with a fixed address, and turn on SNMP on the card (read-only).
2. Open **Admin**, go to the **Integrations** tab and click the **Add integration** tile. In the pop-out, pick
   **UPS network card** from the **Product** list.
3. Type the card's address in **Card address** (for example `192.168.1.60`), pick the **Make** and the **SNMP
   version**, and type the community string (v1 and v2c) or the user, protocols and keys (v3).
4. Click **Test**. A good result reads like `Smart-UPS 1000, firmware UPS 15.5, named 'Rack UPS'. Reading works (25
   readings, read with the APC list).` It shows only the model, firmware and name, never the address, the serial
   number or a secret. **Save UPS** stays switched off until a Test has worked.
5. Give it a name and an **Area** if you like, and click **Save UPS**. The UPS now has its own tile on the
   **Integrations** tab and its own **UPS network cards** card below, with its status, a rename box, its connection
   settings and **Remove**. Under **User dashboards**, click **Edit cards** on a dashboard and tick **UPS**. See
   [the card](../cards/ups.md).

You can add up to **four** UPS. Under **Advanced** you can change the port (usually 161) and how often Stagewatch asks
(5 to 300 seconds; the default is 10). Under **Connection settings** on a saved UPS you can change the address, make,
version and keys, and **Test** the changes before you save them. A saved UPS keeps its secrets when you leave those
boxes empty.

The address must be an **IP address on a private network**, such as `192.168.x.x`, `10.x.x.x` or `172.16.x.x`. Host
names are refused, and so are public addresses. **Test** only uses port 161, or the port of a UPS you have already
saved.

### Plain failure messages

| Message | What to check |
|---|---|
| Use a private network address | Use the card's own address on your network |
| Check the address and the SNMP settings | The address and the version, user and protocols are valid |
| SNMPv3 needs a user name / The key needs 8 characters or more | Fill in the v3 boxes |
| SNMPv3 encryption needs authentication | Turn authentication on, or turn encryption off |
| No answer from the UPS card | The card is on, SNMP is on, the address and community string are right, and this computer can reach the card |
| The UPS card refused the request | The community string, v3 user or keys are wrong, or the card does not allow this address |
| The card answered but gave no UPS readings | Try another **Make**, or check that the card is a UPS card |
| Could not read the UPS card | Try again. If it keeps happening, check the card's firmware and the network |

The error text never repeats the address or a secret you typed.

## Alarms

The alarms are silent, advisory notices on the UPS's own device. They clear by themselves when the condition ends.

| Notice | When |
|---|---|
| on battery | The UPS is running from its battery (alert) |
| battery at N% | On battery with 30 % or less left (alert) |
| battery low, fault or depleted | The UPS reports it (alert) |
| battery needs replacing | The UPS says so (advisory) |
| output bypass or off | The load is not being protected (advisory) |
| last self-test failed or warning | The last self-test did not pass (advisory) |

Stagewatch cannot tell how long the UPS will really last. The runtime is the UPS's own estimate, and it changes with
the load.

## Offline and gaps

If a card does not answer, Stagewatch tries again after the poll time, then waits a little longer each time, up to a
minute. While it is away the device status is **Missing**, with a silent notice, and the card shows the UPS as
**OFFLINE** with its last values dimmed. It is never shown as online until a reading has arrived.

## Emulate mode

`stagewatch --emulate` adds one simulated UPS, **Rack UPS**, with its card on the stock wall dashboard. A ten-minute
loop shows mains, then a power cut at four minutes that lasts two minutes (the battery drains), and then recovery.
Any private address will "find" the simulated UPS when you press Test. Everything is labelled simulated.

## What was not checked

No real APC or Eaton card has been tried. The object numbers for each make, the scale of each value (some cards give
tenths) and what a card does for a value it does not support are all from the published layouts. The standard MIB
reads a single-phase UPS (one input and one output line). Three-phase units, and cards with extra sensors such as a
temperature and humidity probe, are not read yet. SNMP traps (alerts the card sends by itself) are not used.

Back to the [integrations list](README.md).
