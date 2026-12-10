SUMMARY = "Antness target-neutral Linux reference application"
DESCRIPTION = "A dependency-free shell application for reference image packaging."
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://LICENSE;md5=c0fabea56b4280052b9128fe859c5e03"

SRC_URI = "file://antness-reference.sh file://LICENSE"
S = "${UNPACKDIR}"

do_install() {
    install -d ${D}${bindir}
    install -m 0755 ${UNPACKDIR}/antness-reference.sh ${D}${bindir}/antness-reference
}

FILES:${PN} += "${bindir}/antness-reference"
