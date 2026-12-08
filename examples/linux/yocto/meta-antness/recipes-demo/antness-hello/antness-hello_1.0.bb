SUMMARY = "Antness Yocto reference application"
LICENSE = "CLOSED"
SRC_URI = "file://hello.sh"
S = "${WORKDIR}"

do_install() {
    install -d ${D}${bindir}
    install -m 0755 ${WORKDIR}/hello.sh ${D}${bindir}/antness-hello
}

FILES:${PN} = "${bindir}/antness-hello"
