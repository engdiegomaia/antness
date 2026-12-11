# ALSA SoC (ASoC)

The audio framework for embedded SoCs: codec drivers, platform (CPU DAI + DMA) drivers,
machine drivers, DAPM, and how to debug silence.

## Contents
- [The three-way split](#the-three-way-split)
- [DAI formats and clock roles](#dai-formats-and-clock-roles)
- [Codec class driver](#codec-class-driver)
- [Controls (kcontrols) and TLV](#controls-kcontrols-and-tlv)
- [DAPM](#dapm)
- [Platform class driver](#platform-class-driver)
- [Machine class driver](#machine-class-driver)
- [simple-audio-card vs a custom machine driver](#simple-audio-card-vs-a-custom-machine-driver)
- [Debugging checklist](#debugging-checklist)
- [Pitfalls](#pitfalls)

## The three-way split

| Layer | Owns | Lives in |
|---|---|---|
| **Codec** (component) driver | The audio chip: registers, mixers, amplifiers, its DAI | `sound/soc/codecs/` |
| **Platform** driver | The SoC side: CPU DAI (SAI/SSI/I2S/SPDIF controller) + PCM DMA | `sound/soc/<vendor>/` |
| **Machine** driver | The board: which DAI talks to which codec, clocking, routing to physical jacks | `sound/soc/<vendor>/` or generic |

The split exists so one codec driver works on every SoC and one CPU DAI driver works with
every codec. Board specifics belong in the machine layer (or, better, in the device tree).

## DAI formats and clock roles

`SND_SOC_DAIFMT_I2S`, `_LEFT_J`, `_RIGHT_J`, `_DSP_A`, `_DSP_B`, `_PDM`, plus clock inversion
`_NB_NF` / `_NB_IF` / `_IB_NF` / `_IB_IF` (normal/inverted bit clock and frame clock).

**Terminology rename to flag:** the master/slave naming was replaced by provider/consumer.

| Old | New | Meaning |
|---|---|---|
| `SND_SOC_DAIFMT_CBM_CFM` | `SND_SOC_DAIFMT_CBP_CFP` | Codec provides bit clock and frame clock |
| `SND_SOC_DAIFMT_CBS_CFS` | `SND_SOC_DAIFMT_CBC_CFC` | Codec consumes both (CPU provides) |
| `CBM_CFS` / `CBS_CFM` | `CBP_CFC` / `CBC_CFP` | Mixed |

DT bindings use `bitclock-master` / `frame-master` phandles (and newer
`bitclock-provider`/`frame-provider` spellings in some bindings). Old and new code coexist in
the tree; mixing them up gives you a link where both ends drive the clock, or neither does —
which is the number one cause of no audio at all.

## Codec class driver

```c
static const struct snd_soc_component_driver my_component = {
        .controls       = my_snd_controls,
        .num_controls   = ARRAY_SIZE(my_snd_controls),
        .dapm_widgets   = my_dapm_widgets,
        .num_dapm_widgets = ARRAY_SIZE(my_dapm_widgets),
        .dapm_routes    = my_dapm_routes,
        .num_dapm_routes = ARRAY_SIZE(my_dapm_routes),
        .idle_bias_on   = 1,
        .endianness     = 1,
};

static struct snd_soc_dai_driver my_dai = {
        .name = "my-codec-hifi",
        .playback = { .stream_name = "Playback", .channels_min = 1, .channels_max = 2,
                      .rates = SNDRV_PCM_RATE_8000_48000,
                      .formats = SNDRV_PCM_FMTBIT_S16_LE | SNDRV_PCM_FMTBIT_S24_LE },
        .capture  = { ... },
        .ops = &my_dai_ops,
};

devm_snd_soc_register_component(dev, &my_component, &my_dai, 1);
```

Use regmap as the register backend and set `.regmap` via `devm_regmap_init_i2c()` in probe;
`snd_soc_component_read()/_write()/_update_bits()` then route through it, and the cache gives
you suspend/resume restore for free (see `regmap-mfd-syscon.md`).

`struct snd_soc_dai_ops`:

| Callback | Purpose |
|---|---|
| `startup` / `shutdown` | Per-stream open/close; apply constraints here |
| `set_sysclk` | The machine driver tells the codec its MCLK frequency and source |
| `set_pll` | Program an internal PLL from MCLK to the required bit clock |
| `set_fmt` | Apply the DAI format and clock roles |
| `set_tdm_slot` | TDM slot count, width and active mask |
| `hw_params` | Rate/format/channels are now known — program dividers |
| `trigger` | START/STOP/PAUSE, may be called in atomic context |
| `mute_stream` | Mute/unmute with a direction argument |

**API change:** `digital_mute(dai, mute)` was replaced by `mute_stream(dai, mute, direction)`
(and `no_capture_mute` to opt out of the capture side). Older examples use `digital_mute`.

`trigger` can run from the PCM's atomic context — do not sleep there and do not do an I2C
write. Do the slow work in `hw_params`/`prepare` and only flip a cheap bit in `trigger`.

## Controls (kcontrols) and TLV

```c
static const DECLARE_TLV_DB_SCALE(dac_tlv, -9500, 50, 1);
/* min -95.00 dB, 0.50 dB per step, mute at the lowest value */

static const struct snd_kcontrol_new my_snd_controls[] = {
        SOC_DOUBLE_R_TLV("DAC Playback Volume", REG_DACL, REG_DACR, 0, 0xff, 0, dac_tlv),
        SOC_SINGLE("DAC Playback Switch", REG_MUTE, 3, 1, 1),
        SOC_ENUM("Mic Bias Level", mic_bias_enum),
};
```

- Naming matters: userspace mixers (`alsamixer`, PulseAudio, PipeWire) key off the ALSA
  control-name conventions (`... Playback Volume`, `... Playback Switch`, `... Capture
  Volume`). A nonstandard name means the control exists but no mixer uses it.
- A correct TLV is what lets userspace show real dB values and do sane volume curves. Guessing
  the TLV gives you a volume slider that behaves nothing like the hardware.
- `SOC_SINGLE`, `SOC_DOUBLE`, `SOC_DOUBLE_R` (separate L/R registers), `SOC_ENUM` /
  `SOC_ENUM_SINGLE_DECL`, and `SOC_SINGLE_EXT`/`SOC_ENUM_EXT` with custom get/put when the
  value is not a simple register field.
- Inspect with `amixer -c0 contents`.

## DAPM

Dynamic Audio Power Management models the codec and board as a graph of **widgets** connected
by **routes**. The core powers up only widgets on an active path between an enabled endpoint
and a running stream, and powers everything else down. This is why a correctly described
codec consumes almost nothing when idle — and why an incompletely described one is silent.

```c
static const struct snd_soc_dapm_widget my_dapm_widgets[] = {
        SND_SOC_DAPM_OUTPUT("HPOUT"),
        SND_SOC_DAPM_DAC("DAC", "Playback", REG_PWR, 3, 0),
        SND_SOC_DAPM_PGA("HP Amp", REG_PWR, 4, 0, NULL, 0),
        SND_SOC_DAPM_SUPPLY("VREF", REG_PWR, 7, 0, NULL, 0),
        SND_SOC_DAPM_MUX("Output Mux", SND_SOC_NOPM, 0, 0, &out_mux_control),
};

static const struct snd_soc_dapm_route my_dapm_routes[] = {
        /* sink,      control,        source */
        { "HP Amp",  NULL,           "DAC" },
        { "HPOUT",   NULL,           "HP Amp" },
        { "HP Amp",  NULL,           "VREF" },
        { "Output Mux", "DAC Path",  "DAC" },
};
```

Widget kinds: `INPUT`/`OUTPUT` (codec pins), `MIC`/`HP`/`SPK`/`LINE` (board connectors),
`DAC`/`ADC`, `PGA`, `MIXER`/`MIXER_NAMED_CTL`, `MUX`, `SUPPLY`/`REGULATOR_SUPPLY`/`CLOCK_SUPPLY`,
`AIF_IN`/`AIF_OUT` (the DAI endpoints), `SIGGEN`, and `PRE`/`POST` for ordering hacks.

- The third element of a route is the **source**, the first is the **sink**. Reversing them
  builds a graph that never connects.
- `SND_SOC_NOPM` as the register means "no power control of its own" — used for muxes and
  mixers whose power comes from elsewhere.
- Event callbacks with `SND_SOC_DAPM_PRE_PMU` / `POST_PMU` / `PRE_PMD` / `POST_PMD` let you
  run sequencing (charge pump enable, pop suppression delay) around a widget's power change.
- Bias levels `OFF → STANDBY → PREPARE → ON` are the codec-wide analog state; implement
  `set_bias_level` for reference voltage ramping.
- Pins not driven by a stream (an always-on speaker enable, a mic bias for a wake word engine)
  need `snd_soc_dapm_force_enable_pin()` or `ignore_suspend`.

**The symptom to recognise:** everything opens, `aplay` runs to completion, no sound. Nine
times out of ten a DAPM path is incomplete, so the output widget is powered off. Check
`/sys/kernel/debug/asoc/<card>/dapm/` — each widget has a file showing its power state and
its connections.

## Platform class driver

Two components on the SoC side:

1. **CPU DAI driver** — the SAI/SSI/I2S/ESAI controller. Same `snd_soc_dai_driver` +
   `snd_soc_dai_ops` shape as a codec DAI, plus clock programming for BCLK/LRCLK when the CPU
   is the clock provider.
2. **PCM component** — moves samples between the DMA buffer and the controller FIFO.

Use the generic dmaengine PCM rather than open-coding:

```c
static const struct snd_dmaengine_pcm_config my_pcm_config = {
        .prepare_slave_config = snd_dmaengine_pcm_prepare_slave_config,
        .pcm_hardware = &my_pcm_hardware,
        .prealloc_buffer_size = 64 * 1024,
};
devm_snd_dmaengine_pcm_register(dev, &my_pcm_config, 0);
```

It handles buffer allocation, cyclic DMA setup and `snd_pcm_period_elapsed()` for you. Flags
like `SND_DMAENGINE_PCM_FLAG_NO_RESIDUE` cover controllers whose DMA cannot report residue.

`struct snd_pcm_hardware` constraints that matter:

| Field | Consequence |
|---|---|
| `period_bytes_min/max`, `periods_min/max` | Period size sets the interrupt rate and therefore latency; too small and you get xruns, too large and latency is poor |
| `buffer_bytes_max` | Total ring size |
| `fifo_size` | Used by userspace latency calculations |
| `SNDRV_PCM_INFO_INTERLEAVED`, `_BLOCK_TRANSFER`, `_MMAP`, `_MMAP_VALID`, `_PAUSE` | Capabilities userspace relies on |

Audio DMA is cyclic: one descriptor ring, a callback per period, no re-arming. See the
`dmaengine_prep_dma_cyclic()` notes in `memory-and-dma.md`.

## Machine class driver

```c
SND_SOC_DAILINK_DEFS(hifi,
        DAILINK_COMP_ARRAY(COMP_EMPTY()),                       /* cpu, filled from DT */
        DAILINK_COMP_ARRAY(COMP_CODEC(NULL, "my-codec-hifi")),
        DAILINK_COMP_ARRAY(COMP_EMPTY()));                      /* platform */

static struct snd_soc_dai_link my_link = {
        .name = "HiFi",
        .stream_name = "HiFi",
        .dai_fmt = SND_SOC_DAIFMT_I2S | SND_SOC_DAIFMT_NB_NF |
                   SND_SOC_DAIFMT_CBC_CFC,
        .init = my_dai_init,
        .ops  = &my_link_ops,            /* .hw_params sets sysclk/PLL per rate */
        SND_SOC_DAILINK_REG(hifi),
};

static struct snd_soc_card my_card = {
        .name = "my-board",
        .owner = THIS_MODULE,
        .dai_link = &my_link,
        .num_links = 1,
        .dapm_widgets = board_widgets,      /* SND_SOC_DAPM_HP("Headphone Jack", NULL) */
        .dapm_routes  = board_routes,       /* { "Headphone Jack", NULL, "HPOUT" } */
};
devm_snd_soc_register_card(dev, &my_card);
```

**API change:** the old `cpu_dai_name` / `codec_dai_name` / `platform_name` string fields were
replaced by the `snd_soc_dai_link_component` arrays and the `SND_SOC_DAILINK_DEFS` /
`SND_SOC_DAILINK_REG` macros. Old examples set the string fields directly and will not
compile against a modern tree.

The machine layer also:
- Connects codec pins to board connectors in DAPM (`"Headphone Jack" ← "HPOUT"`), optionally
  taken from the DT `audio-routing` property via `snd_soc_of_parse_audio_routing()`.
- Sets the card name from DT with `snd_soc_of_parse_card_name()`.
- Sets MCLK per sample rate in `ops->hw_params` (`snd_soc_dai_set_sysclk()` /
  `_set_pll()` / `_set_tdm_slot()`).
- Handles jack detection (`snd_soc_card_jack_new()`, `snd_soc_jack_add_gpios()`).
- Returns `-EPROBE_DEFER` cleanly — it is the last thing to probe, after every DAI exists.

## simple-audio-card vs a custom machine driver

Try the generic machine drivers first:

| Driver | Use |
|---|---|
| `simple-audio-card` | One CPU DAI ↔ one codec, fixed or `mclk-fs`-derived clocking, routing in DT |
| `audio-graph-card` / `audio-graph-card2` | Same, expressed with the OF graph binding; preferred for complex topologies |

Write a custom machine driver only when you need something they cannot express: multi-codec
links, non-trivial per-rate PLL programming, amplifier enable sequencing with delays, jack
detection with custom debounce, or a DSP in the path.

A codec-less link (`dummy` codec) is the right model for a raw I2S/SPDIF/TDM connector with
no controllable chip on the far end.

## Debugging checklist

1. `aplay -l` / `arecord -l` — does the card exist at all? If not, the machine driver failed
   to probe; check dmesg for `-EPROBE_DEFER` loops or a DAI name mismatch.
2. `amixer -c0 contents` — are the volumes unmuted and non-zero? Most codecs boot muted.
3. `/sys/kernel/debug/asoc/<card>/dapm/*` — which widgets are powered? Trace the path from
   the AIF widget to the output connector and find where it stops.
4. `/sys/kernel/debug/regmap/<codec-dev>/registers` — do the registers hold what you expect?
5. Scope BCLK and LRCLK at the connector. No clocks ⇒ clock-role mismatch or the CPU DAI is
   not running. Wrong LRCLK frequency ⇒ sample rate/divider bug.
6. `aplay -D hw:0,0 -f S16_LE -r48000 -c2 /dev/urandom` — noise proves the data path;
   silence with correct clocks points back at DAPM or the analog section.
7. Xruns under load ⇒ period size too small, DMA latency, or a `trigger` callback doing slow
   work.
8. Distorted or half-speed audio ⇒ TDM slot width, `bits_per_word` or frame-sync polarity
   mismatch between the two ends of the link.

## Pitfalls

- Clock provider/consumer configured the same way on both ends of the DAI link.
- DAPM routes written sink/source backwards.
- A supply widget (`VREF`, `MICBIAS`, an external amplifier enable) missing from the graph, so
  it never powers up.
- Doing I2C writes in `trigger`.
- Registering the card before all DAIs exist instead of letting deferred probe work.
- A TLV that does not match the hardware's dB steps.
- Forgetting `ignore_suspend` on a path that must survive system suspend (always-on alarm).
- Using the removed `digital_mute` / `cpu_dai_name` / `CBM_CFM` spellings from an old example
  against a modern kernel.

Sources: *Mastering Linux Device Driver Development*, chapters 5–6. This reference is an original domain-knowledge synthesis rather than a direct summary of those chapters; verify APIs and subsystem behavior against the target kernel.
