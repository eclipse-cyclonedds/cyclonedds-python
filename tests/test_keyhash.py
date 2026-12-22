"""
The key hash is optional and not used by Cyclone DDS itself, but it has to be the same for all writers.
RTPS 2.5 9.6.4.8: it is the big-endian PLAIN_CDR2 representation of the key, or the MD5 hash thereof if
the maximum size of that is more than 16 bytes. The data representation of the sample does not matter.

Cyclone DDS C does the same since "Use PLAIN_CDR2 for RTPS KeyHash" (eclipse-cyclonedds/cyclonedds#2498).
The releases up to and including 11.1.1 use the data representation of the sample, there the key hash of
an XCDR1 sample may be different.
"""

from dataclasses import dataclass
from hashlib import md5
import os
import struct
import time

import pytest

from cyclonedds.core import Policy, Qos
from cyclonedds.domain import Domain, DomainParticipant
from cyclonedds.idl import IdlStruct, IdlUnion
from cyclonedds.idl.annotations import appendable, final, keylist
from cyclonedds.idl.types import case, char, int32, int64, uint8
from cyclonedds.pub import DataWriter
from cyclonedds.sub import DataReader
from cyclonedds.topic import Topic
from cyclonedds.util import duration


@dataclass
@final
@keylist(["a", "b", "c"])
class AlignedKey(IdlStruct):
    a: uint8
    b: int64
    c: uint8


@dataclass
@appendable
@keylist(["a", "b"])
class AppendableKey(IdlStruct):
    a: int64
    b: int64


@dataclass
@final
@keylist(["name"])
class StringKey(IdlStruct):
    name: str


@final
class UnionKey(IdlUnion, discriminator=char, discriminator_is_key=True):
    a: case["a", int32]
    b: case["b", str]


def config(external_domain_id, extra=""):
    # Domains in the same process only use the network if they are different domains
    own = f"<Domain><Discovery><ExternalDomainId>{external_domain_id}</ExternalDomainId></Discovery>{extra}</Domain>"
    return ",".join(filter(None, (os.environ.get("CYCLONEDDS_URI"), own)))


@pytest.mark.parametrize("use_version_2", [False, True])
@pytest.mark.parametrize("sample,keyhash", [
    # 13 bytes, it would be 17 in XCDR1 because that aligns an int64 to 8 bytes
    (AlignedKey(1, 2, 3), struct.pack(">B3xqB3x", 1, 2, 3)),
    # 16 bytes, there is no DHEADER in PLAIN_CDR2
    (AppendableKey(1, 2), struct.pack(">qq", 1, 2)),
    # no maximum size, so MD5 is used even for a short key, which is not padded
    (StringKey("x"), md5(struct.pack(">I2s", 2, b"x\0")).digest()),
    (UnionKey(b="x"), b"b" + bytes(15)),
], ids=lambda value: type(value).__name__ if not isinstance(value, bytes) else "")
def test_keyhash(tmp_path, use_version_2, sample, keyhash):
    capture = tmp_path / "capture.pcap"
    qos = Qos(
        Policy.Reliability.Reliable(duration(seconds=5)),
        Policy.DataRepresentation(use_cdrv0_representation=not use_version_2, use_xcdrv2_representation=use_version_2)
    )
    writer_domain = Domain(201, config(200, "<Internal><GenerateKeyhash>true</GenerateKeyhash></Internal>"
                                            f"<Tracing><PacketCaptureFile>{capture}</PacketCaptureFile></Tracing>"))
    reader_domain = Domain(202, config(200))
    writer_dp, reader_dp = DomainParticipant(201), DomainParticipant(202)
    dw = DataWriter(writer_dp, Topic(writer_dp, "KeyHash", type(sample)), qos=qos)
    dr = DataReader(reader_dp, Topic(reader_dp, "KeyHash", type(sample)), qos=qos)

    deadline = time.monotonic() + 10
    while not (dw.get_matched_subscriptions() and dr.get_matched_publications()):
        assert time.monotonic() < deadline, "no match"
        time.sleep(0.01)
    dw.write(sample)
    assert dr.take_one(timeout=duration(seconds=5)) == sample

    # deleting the domain closes the capture
    del dw, dr, writer_dp, reader_dp, writer_domain, reader_domain
    assert struct.pack("=HH", 0x70, 16) + keyhash in capture.read_bytes()
