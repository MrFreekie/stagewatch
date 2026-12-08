# UPS

The state of the UPS units in your rack, such as an APC Smart-UPS or an Eaton: are they on mains or battery, how full
is the battery, how long will it last, and how hard is each one working. It answers "if the mains drops, how long do I
have?".

This is a convenience view. It is not a protection system. Stagewatch only reads each UPS. It never switches an
outlet, starts a test, shuts the UPS down or changes a setting.

Part of the [dashboard cards](README.md). The card stays hidden until at least one UPS is set up. Add UPS in Admin: see
[UPS network cards](../integrations/ups.md). Then tick **UPS** under **User dashboards → Edit cards**. It is never
added by default, and it is full width only.

## What you see

There is one tile per UPS, with its name and model. Each tile shows:

- **A status word and a symbol**, never colour alone: **✓ OK**, **▲ CHECK**, **▲ ON BATTERY**, **— OFFLINE** or **●
  Starting**.
- **On mains** or **On battery**, and the **battery charge** as a number and as a bar.
- **Runtime**: how long the UPS estimates it can run on its battery at the present load, for example `14 min`.
- **Load**: how much of the UPS's capacity is in use, as a number and as a bar.
- **Input** and **Output**: volts and hertz.
- **Battery**: its temperature.
- **Self-test**: the last result, such as `passed`.
- **Cause**: while on battery, why it switched, such as `blackout` or `brownout`.
- **Anything wrong**, listed under the tile with a ▲: on battery, low battery, a battery that needs replacing, output
  in bypass or off, or a self-test that did not pass.

If the UPS has not given a value, the card shows **—**. A missing value is never shown as zero.

The **wall layout** shows less and in bigger type: the name, the status word, mains or battery, the charge, the
runtime and the load.

## What the words mean

| Word | Meaning |
|---|---|
| **✓ OK** | On mains and nothing is wrong. |
| **▲ CHECK** | On mains, but something needs a look: a battery that needs replacing, a low or faulty battery, bypass, or a self-test that did not pass. |
| **▲ ON BATTERY** | The UPS is running from its battery. Alert level. |
| **— OFFLINE** | Stagewatch cannot reach the UPS's network card. |
| **● Starting** | Stagewatch has not had the first reading yet. |

Nothing on this card makes a sound. The same conditions are silent notices in the alarm log.

## When a UPS is away

- **OFFLINE** UPS keep their last values on screen, **dimmed and struck through**, with a line such as `OFFLINE, last
  heard 3 min ago`. Those figures are not live. Nothing is filled in for the time the card was away.
- The card's **Online / Offline** label in the top-right corner shows the worst UPS. Click it for what to check.

## On other cards

- On a dashboard **with** this card, the UPS readings (volts, hertz, load, charge and so on) are not repeated on the
  **Equipment** card. On a dashboard **without** it, they appear there, as other Equipment readings do.
- A power cut and the end of it are marked on the timeline and the chart.
- UPS readings never count towards the site averages.
