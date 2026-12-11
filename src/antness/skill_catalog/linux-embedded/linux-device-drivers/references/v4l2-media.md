# V4L2, sub-devices, async and the media controller

Video capture drivers on embedded SoCs: the bridge driver, videobuf2, sub-devices, fwnode
graph binding, the media controller, and the userspace capture API.

## Contents
- [Architecture](#architecture)
- [Registering the pieces](#registering-the-pieces)
- [File operations and ioctl dispatch](#file-operations-and-ioctl-dispatch)
- [The format ioctl contract](#the-format-ioctl-contract)
- [videobuf2](#videobuf2)
- [Sub-devices](#sub-devices)
- [Media bus codes vs pixel formats](#media-bus-codes-vs-pixel-formats)
- [V4L2 async and the DT graph](#v4l2-async-and-the-dt-graph)
- [Media controller](#media-controller)
- [Controls framework](#controls-framework)
- [Userspace capture recipe](#userspace-capture-recipe)
- [Tools and compliance](#tools-and-compliance)
- [Pitfalls](#pitfalls)

## Architecture

| Object | Role |
|---|---|
| `struct v4l2_device` | Top-level glue for one hardware instance; owns the notify/control plumbing |
| `struct video_device` | A `/dev/videoN` node; where ioctls land |
| `struct vb2_queue` | The buffer queue behind that node |
| `struct v4l2_subdev` | A non-DMA block: image sensor, CSI-2 receiver, ISP stage, serialiser/deserialiser. Optionally `/dev/v4l-subdevX` |
| **bridge / host driver** | The SoC side that owns DMA and the video node, and drives the sub-devices |
| `struct media_device` | The topology: entities, pads, links, `/dev/mediaN` |

A typical MIPI CSI camera pipeline: sensor subdev → CSI-2 receiver subdev → (ISP subdevs) →
capture bridge with DMA → `/dev/video0`.

## Registering the pieces

```c
v4l2_device_register(dev, &st->v4l2_dev);

st->vdev.fops       = &my_fops;
st->vdev.ioctl_ops  = &my_ioctl_ops;
st->vdev.v4l2_dev   = &st->v4l2_dev;
st->vdev.queue      = &st->queue;
st->vdev.lock       = &st->lock;         /* core serialises ioctls on this mutex */
st->vdev.release    = video_device_release_empty;
st->vdev.device_caps = V4L2_CAP_VIDEO_CAPTURE | V4L2_CAP_STREAMING;

video_register_device(&st->vdev, VFL_TYPE_VIDEO, -1);
```

Registration publishes the node immediately — the queue, controls, mutex and sub-device links
must all be in place first. In an async pipeline, register the video node from the notifier's
`.complete` callback, not from probe, so the node never exists without its sensor.

## File operations and ioctl dispatch

Use the vb2 helper fops rather than writing them:

```c
static const struct v4l2_file_operations my_fops = {
        .owner          = THIS_MODULE,
        .open           = v4l2_fh_open,
        .release        = vb2_fop_release,
        .unlocked_ioctl = video_ioctl2,
        .mmap           = vb2_fop_mmap,
        .poll           = vb2_fop_poll,
        .read           = vb2_fop_read,       /* only if you support read() mode */
};
```

`video_ioctl2()` validates and dispatches into `struct v4l2_ioctl_ops`, which you fill with
`vidioc_*` callbacks. The vb2 helpers (`vb2_ioctl_reqbufs`, `_querybuf`, `_qbuf`, `_dqbuf`,
`_streamon`, `_streamoff`, `_create_bufs`, `_expbuf`) can be plugged straight in — do not
reimplement them.

`v4l2_fh` (file handle) is what carries per-open state, the control handler and the event
queue. Use `v4l2_fh_open` and the matching release.

## The format ioctl contract

| ioctl | Contract |
|---|---|
| `VIDIOC_QUERYCAP` | Fill driver/card/bus_info and `device_caps`. Userspace checks this first |
| `VIDIOC_ENUM_FMT` | Enumerate supported pixel formats, index 0..n, return `-EINVAL` past the end |
| `VIDIOC_ENUM_FRAMESIZES` / `_FRAMEINTERVALS` | Discrete list or a stepwise range |
| `VIDIOC_TRY_FMT` | **Clamp and adjust**, never fail for an unsupported value |
| `VIDIOC_S_FMT` | Same adjustment as TRY, then apply. Return the adjusted format |
| `VIDIOC_G_FMT` | The current format; must always be valid, even right after open |
| `VIDIOC_G/S_PARM` | Frame interval |

The clamping rule is the one most often broken. Userspace legitimately asks for 7777×3333 to
discover what it can get; returning `-EINVAL` instead of the nearest supported size breaks
every generic application and fails `v4l2-compliance`.

Always fill `bytesperline` and `sizeimage` consistently, including padding, and set
`colorspace`, `field` and `quantization` — generic consumers use them.

## videobuf2

vb2 owns buffer allocation, mmap/DMABUF export, and the queue state machine.

```c
q->type            = V4L2_BUF_TYPE_VIDEO_CAPTURE;
q->io_modes        = VB2_MMAP | VB2_DMABUF;
q->drv_priv        = st;
q->buf_struct_size = sizeof(struct my_buffer);   /* embeds struct vb2_v4l2_buffer first */
q->ops             = &my_vb2_ops;
q->mem_ops         = &vb2_dma_contig_memops;
q->timestamp_flags = V4L2_BUF_FLAG_TIMESTAMP_MONOTONIC;
q->lock            = &st->lock;
q->dev             = dev;
vb2_queue_init(q);
```

Choosing `mem_ops`:

| mem_ops | Use when |
|---|---|
| `vb2_dma_contig_memops` | The DMA engine needs one physically contiguous buffer (most simple SoC capture blocks). Needs CMA |
| `vb2_dma_sg_memops` | The DMA engine walks a scatter-gather list |
| `vb2_vmalloc_memops` | No DMA at all (virtual/test drivers, USB drivers that copy) |

`struct vb2_ops` contracts:

| Callback | Contract |
|---|---|
| `queue_setup` | Validate/return number of buffers and per-plane sizes. Honour `*nplanes` already set (the "`sizes[0] < required`→`-EINVAL`" path) |
| `buf_prepare` | Per-buffer validation; set `vb2_set_plane_payload()` |
| `buf_queue` | Hand the buffer to hardware or put it on your pending list |
| `start_streaming` | Start DMA. **On failure, return every buffer you hold with `VB2_BUF_STATE_QUEUED`** and return the error |
| `stop_streaming` | Stop DMA and **return every buffer you own with `VB2_BUF_STATE_ERROR`** |
| `buf_finish` | Post-processing before DQBUF |
| `wait_prepare` / `wait_finish` | Only if you do not use `q->lock` |

Completion: `vb2_buffer_done(&buf->vb2.vb2_buf, VB2_BUF_STATE_DONE)` after setting
`vb->vb2_buf.timestamp` and `vbuf->sequence`.

**The number one vb2 bug** is `stop_streaming` not returning every buffer. The symptom is an
application that hangs forever in `close()` or `STREAMOFF`, because vb2 waits for buffers it
will never get back. Keep an explicit list of buffers handed to hardware and drain it.

Note `min_buffers_needed` was renamed `min_queued_buffers` in recent kernels — verify which
your tree uses.

## Sub-devices

```c
v4l2_i2c_subdev_init(&st->sd, client, &my_subdev_ops);   /* for an I2C sensor */
st->sd.flags |= V4L2_SUBDEV_FL_HAS_DEVNODE;
st->pad.flags = MEDIA_PAD_FL_SOURCE;
media_entity_pads_init(&st->sd.entity, 1, &st->pad);
st->sd.entity.function = MEDIA_ENT_F_CAM_SENSOR;
v4l2_async_register_subdev_sensor(&st->sd);
```

`v4l2_subdev_ops` is split:

| Group | Typical ops |
|---|---|
| `core` | `s_power` (legacy — prefer runtime PM), `log_status`, `subscribe_event` |
| `video` | `s_stream` — start/stop streaming on this block |
| `pad` | `enum_mbus_code`, `enum_frame_size`, `enum_frame_interval`, `get_fmt`, `set_fmt`, `get_selection`/`set_selection`, `get_frame_desc` |

`V4L2_SUBDEV_FORMAT_TRY` operates on a scratch state (so an application can probe
combinations without disturbing a running pipeline); `V4L2_SUBDEV_FORMAT_ACTIVE` changes the
hardware configuration. The scratch storage moved from `struct v4l2_subdev_pad_config` to
`struct v4l2_subdev_state` with its own locking helpers — old drivers and old examples use
the pad-config form; verify which your kernel expects.

Sensor power sequencing belongs in runtime PM callbacks on the subdev's `struct device`, not
in `s_power`: regulators on → clock on → reset released → datasheet delay → I2C accessible.
Getting the order or the delays wrong gives intermittent "failed to read chip ID" at probe.

## Media bus codes vs pixel formats

These are different namespaces and confusing them is a classic bug:

- `MEDIA_BUS_FMT_*` (e.g. `MEDIA_BUS_FMT_SGRBG10_1X10`, `MEDIA_BUS_FMT_UYVY8_1X16`) describes
  what travels **on the wire between two pads** — bit depth, lane packing, Bayer order.
- `V4L2_PIX_FMT_*` (e.g. `V4L2_PIX_FMT_SGRBG10`, `V4L2_PIX_FMT_YUYV`) describes **memory
  layout** of a captured frame.

The bridge driver maps one to the other. Format negotiation walks the pipeline pad by pad:
each link's source-pad format must be compatible with its sink-pad format, which is what
`link_validate` checks. A mismatch shows up as `-EPIPE` on `STREAMON`.

## V4L2 async and the DT graph

A sensor on I2C probes independently of the CSI bridge, in an unpredictable order. The async
framework lets the bridge declare "I need these sub-devices" and be told when they arrive.

```dts
&csi {
        port {
                csi_in: endpoint {
                        remote-endpoint = <&sensor_out>;
                        data-lanes = <1 2>;
                        clock-lanes = <0>;
                        bus-type = <4>;              /* MIPI CSI-2 D-PHY */
                };
        };
};

&i2c2 {
        sensor@36 {
                compatible = "sony,imx219";
                clocks = <&clk_cam>;
                reset-gpios = <&gpio1 5 GPIO_ACTIVE_LOW>;
                port {
                        sensor_out: endpoint {
                                remote-endpoint = <&csi_in>;
                                data-lanes = <1 2>;
                                link-frequencies = /bits/ 64 <456000000>;
                        };
                };
        };
};
```

Bridge side:

```c
v4l2_async_nf_init(&st->notifier, &st->v4l2_dev);
v4l2_async_nf_parse_fwnode_endpoints(dev, &st->notifier,
                                     sizeof(struct my_asd), parse_endpoint);
st->notifier.ops = &my_notify_ops;      /* .bound, .complete, .unbind */
v4l2_async_nf_register(&st->notifier);
```

Create the media links in `.bound` and register the video node in `.complete`.

**Naming change to flag:** the `v4l2_async_notifier_*` functions were renamed to the shorter
`v4l2_async_nf_*` forms, and `v4l2_async_register_subdev_sensor_common()` became
`v4l2_async_register_subdev_sensor()`. Older books and drivers use the long names. Verify
against your tree.

`data-lanes` on both endpoints must agree with the board wiring; a mismatch gives a link that
trains but produces corrupted or no frames. `link-frequencies` constrains the sensor driver's
PLL choices — omitting it on a sensor that needs it is a common cause of "sensor streams but
the receiver reports ECC errors".

## Media controller

```c
st->mdev.dev = dev;
strscpy(st->mdev.model, "my-camera", sizeof(st->mdev.model));
media_device_init(&st->mdev);
st->v4l2_dev.mdev = &st->mdev;
...
media_entity_pads_init(&st->vdev.entity, 1, &st->vdev_pad);
media_create_pad_link(&sensor_sd->entity, 0, &st->vdev.entity, 0,
                      MEDIA_LNK_FL_ENABLED | MEDIA_LNK_FL_IMMUTABLE);
media_device_register(&st->mdev);
```

- `MEDIA_LNK_FL_IMMUTABLE` for links that cannot be switched; otherwise userspace enables the
  path with `media-ctl -l`.
- `link_validate` on each entity checks that the formats on both ends of every enabled link
  agree when streaming starts.
- `v4l2_pipeline_pm_get()`/`_put()` power up every entity on the active path;
  `media_pipeline_start()`/`_stop()` lock the pipeline for the duration of streaming.

Userspace workflow for a media-controller-centric device (i.MX8, TI, Rockchip ISPs):

```sh
media-ctl -p                              # print the whole topology
media-ctl -l "'sensor':0 -> 'csi':0 [1]"  # enable a link
media-ctl -V "'sensor':0 [fmt:SGRBG10_1X10/1920x1080]"
v4l2-ctl -d /dev/video0 --set-fmt-video=width=1920,height=1080,pixelformat=RG10 \
         --stream-mmap --stream-count=10
```

With such a device, plain `v4l2-ctl` on the video node is not enough — the pipeline must be
configured first. That is the expected design, not a bug.

## Controls framework

```c
v4l2_ctrl_handler_init(&st->ctrls, 4);
v4l2_ctrl_new_std(&st->ctrls, &my_ctrl_ops, V4L2_CID_EXPOSURE, 1, 65535, 1, 1000);
v4l2_ctrl_new_std_menu(&st->ctrls, &my_ctrl_ops, V4L2_CID_TEST_PATTERN, ...);
if (st->ctrls.error)
        return st->ctrls.error;
st->sd.ctrl_handler = &st->ctrls;
```

- `s_ctrl` applies a value to hardware; `g_volatile_ctrl` is for values that must be read
  back from hardware each time.
- Prefer standard `V4L2_CID_*` controls over custom ones — generic applications only know the
  standard ones.
- `v4l2_ctrl_add_handler()` on the bridge's handler inherits the sensor's controls so they
  appear on `/dev/videoN`, which is what `v4l2-ctl --list-ctrls` and most apps expect.
- Clusters (`v4l2_ctrl_cluster`, auto-clusters) express "manual exposure is only settable
  when auto-exposure is off".
- Set controls up **before** registering the video device; the handler must be complete when
  the node appears.

## Userspace capture recipe

```c
fd = open("/dev/video0", O_RDWR);
ioctl(fd, VIDIOC_QUERYCAP, &cap);                  /* check V4L2_CAP_STREAMING */
ioctl(fd, VIDIOC_S_FMT, &fmt);                     /* re-read fmt: it may be adjusted */
ioctl(fd, VIDIOC_REQBUFS, &req);                   /* count, V4L2_MEMORY_MMAP */
for each i: ioctl(fd, VIDIOC_QUERYBUF, &buf); mmap(...);
for each i: ioctl(fd, VIDIOC_QBUF, &buf);
ioctl(fd, VIDIOC_STREAMON, &type);
loop: poll(fd, POLLIN); ioctl(fd, VIDIOC_DQBUF, &buf); /* use */ ioctl(fd, VIDIOC_QBUF, &buf);
ioctl(fd, VIDIOC_STREAMOFF, &type);
```

- Always re-read the format after `S_FMT`; the driver is allowed (and required) to adjust it.
- `V4L2_MEMORY_MMAP` (kernel-allocated), `USERPTR` (application memory, rarely supported on
  ARM without an IOMMU), `DMABUF` (zero-copy to a GPU/encoder — the right choice for a
  pipeline).
- Multiplanar devices use `V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE` and `fmt.pix_mp` with a plane
  array; a driver exposes one or the other, not both.
- `VIDIOC_DQBUF` returning `-EIO` usually means the driver errored out the buffer; check
  dmesg.

## Tools and compliance

| Tool | Use |
|---|---|
| `v4l2-ctl --all` | Capabilities, formats, controls |
| `v4l2-ctl --stream-mmap --stream-count=N --stream-to=f.raw` | Capture without writing code |
| `v4l2-compliance -d /dev/video0 -f` | **The acceptance test.** Upstream will not take a driver that fails it; it catches most ioctl-contract bugs |
| `media-ctl -p / -l / -V` | Topology and pipeline configuration |
| `yavta` | Low-level capture, including subdev nodes |
| `qv4l2` / `qvidcap` | Quick visual check |
| dynamic debug on the v4l2/videobuf2 modules | Per-ioctl tracing; also the `debug` module parameter many bridge drivers expose |

## Pitfalls

- `stop_streaming` not returning every owned buffer → application hangs on close.
- `start_streaming` failing without returning buffers as `QUEUED`.
- `TRY_FMT`/`S_FMT` returning `-EINVAL` instead of clamping.
- Media bus code confused with pixel format.
- `data-lanes` in the DT endpoints not matching each other or the board.
- Missing `link-frequencies`, so the sensor picks a PLL the receiver cannot lock.
- Async bind never completing, so `/dev/video0` never appears — check `media-ctl -p`, the
  `.complete` callback, and whether both endpoints reference each other.
- Sensor power sequencing (regulator → clock → reset → delay) done in the wrong order, giving
  intermittent probe failures.
- Registering the video node in probe instead of in `.complete`.
- Controls registered after `video_register_device()`.
- Skipping `v4l2-compliance` and discovering the contract violations during review.

Sources: *Mastering Linux Device Driver Development*, chapters 7–9. This reference is an original domain-knowledge synthesis rather than a direct summary of those chapters; verify APIs and subsystem behavior against the target kernel.
