FROM torizon/debian:4.20.0@sha256:b7b000069ace34044ff48a21d00280c8bbab7865643bda7dc6f4c233eedbb27c

WORKDIR /opt/antness
COPY app/antness-reference.sh /opt/antness/antness-reference.sh
RUN chmod 0555 /opt/antness/antness-reference.sh

ENTRYPOINT ["/bin/sh", "/opt/antness/antness-reference.sh"]
