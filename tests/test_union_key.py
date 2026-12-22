"""
The key of a union with a ``@key`` discriminator consists of the discriminator only,
wherever the union is used. The expected keys are those extracted by Cyclone DDS C.
"""

from dataclasses import dataclass
import random

import pytest

from cyclonedds._clayer import ddspy_calc_key
from cyclonedds.core import Policy, Qos
from cyclonedds.domain import DomainParticipant
from cyclonedds.idl import IdlEnum, IdlStruct, IdlUnion
from cyclonedds.idl import annotations as annotate
from cyclonedds.idl.types import case, char, default, int32, int64, sequence, uint8
from cyclonedds.internal import InvalidSample
from cyclonedds.pub import DataWriter
from cyclonedds.sub import DataReader
from cyclonedds.topic import Topic


class Color(IdlEnum):
    RED = 0
    BLUE = 1


@annotate.final
class FinalUnion(IdlUnion, discriminator=int32, discriminator_is_key=True):
    a: case[0, int32]
    b: case[1, str]


@annotate.appendable
class AppendableUnion(IdlUnion, discriminator=int32, discriminator_is_key=True):
    a: case[0, int32]
    b: case[1, str]


@annotate.final
class DefaultUnion(IdlUnion, discriminator=uint8, discriminator_is_key=True):
    a: case[1, int64]
    b: default[str]


@annotate.appendable
class AppendableDefaultUnion(IdlUnion, discriminator=uint8, discriminator_is_key=True):
    a: case[1, int64]
    b: default[str]


@annotate.final
class EnumUnion(IdlUnion, discriminator=Color, discriminator_is_key=True):
    a: case[Color.RED, int32]
    b: case[Color.BLUE, str]


@annotate.final
class CharUnion(IdlUnion, discriminator=char, discriminator_is_key=True):
    a: case["a", int32]
    b: case["\xe9", str]


@dataclass
@annotate.final
class FinalStruct(IdlStruct):
    v: int32
    u: FinalUnion
    annotate.key("u")
    z: int64
    annotate.key("z")


@dataclass
@annotate.appendable
class AppendableStruct(IdlStruct):
    v: int32
    u: AppendableUnion
    annotate.key("u")
    z: int64
    annotate.key("z")


@dataclass
@annotate.mutable
class MutableStruct(IdlStruct):
    v: int32
    u: FinalUnion
    annotate.key("u")
    z: int64
    annotate.key("z")


@dataclass
@annotate.final
class Inner(IdlStruct):
    u: FinalUnion
    p: int32


@dataclass
@annotate.final
class NestedStruct(IdlStruct):
    i: Inner
    annotate.key("i")
    q: int32


@dataclass
@annotate.final
class SequenceStruct(IdlStruct):
    s: sequence[FinalUnion]
    annotate.key("s")
    q: int32


# sample, sample of the same instance, key in XCDR1, key in XCDR2
# Cyclone DDS does not support nested appendable types in XCDR1
keys = [
    (FinalUnion(b="x"), FinalUnion(b="longer"), "01000000", "01000000"),
    (FinalUnion(discriminator=99, value=None), FinalUnion(discriminator=99, value=None), "63000000", "63000000"),
    (AppendableUnion(b="x"), AppendableUnion(b="longer"), "01000000", "0400000001000000"),
    (AppendableUnion(discriminator=99, value=None), AppendableUnion(discriminator=99, value=None),
        "63000000", "0400000063000000"),
    (DefaultUnion(a=1), DefaultUnion(a=2), "01", "01"),
    (DefaultUnion(discriminator=9, value="x"), DefaultUnion(discriminator=9, value="longer"), "09", "09"),
    (AppendableDefaultUnion(discriminator=9, value="x"), AppendableDefaultUnion(discriminator=9, value="longer"),
        "09", "0100000009"),
    (EnumUnion(b="x"), EnumUnion(b="longer"), "01000000", "01000000"),
    (CharUnion(b="x"), CharUnion(b="longer"), "e9", "e9"),
    (FinalStruct(1, FinalUnion(b="x"), 5), FinalStruct(2, FinalUnion(b="longer"), 5),
        "01000000000000000500000000000000", "010000000500000000000000"),
    (AppendableStruct(1, AppendableUnion(b="x"), 5), AppendableStruct(2, AppendableUnion(b="longer"), 5),
        None, "1000000004000000010000000500000000000000"),
    (MutableStruct(1, FinalUnion(b="x"), 5), MutableStruct(2, FinalUnion(b="longer"), 5),
        "017f0800010000000400000001000000017f080002000000080000000500000000000000027f0000",
        "18000000010000400400000001000000020000300500000000000000"),
    (NestedStruct(Inner(FinalUnion(b="x"), 4), 1), NestedStruct(Inner(FinalUnion(b="longer"), 4), 2),
        "0100000004000000", "0100000004000000"),
    (SequenceStruct([FinalUnion(b="x"), FinalUnion(a=1)], 1), SequenceStruct([FinalUnion(b="longer"), FinalUnion(a=2)], 2),
        "020000000100000000000000", "0c000000020000000100000000000000"),
]
key_params = [
    pytest.param(sample, same, version == 2, bytes.fromhex(key), id=f"{type(sample).__name__}-{i}-xcdr{version}")
    for i, (sample, same, *versions) in enumerate(keys)
    for version, key in enumerate(versions, start=1) if key is not None
]


def _topic(dp, datatype):
    return Topic(dp, f"{datatype.__name__}{random.randint(1000000, 9999999)}", datatype)


@pytest.mark.parametrize("sample,same_instance,use_version_2,key", key_params)
def test_union_key_matches_c(sample, same_instance, use_version_2, key):
    idl = type(sample).__idl__
    topic = _topic(DomainParticipant(0), type(sample))
    for s in (sample, same_instance):
        assert ddspy_calc_key(topic._ref, s.serialize(use_version_2=use_version_2)) == key
        assert idl.serialize_key(s, use_version_2=use_version_2) == key

    key_sample = idl.deserialize_key(key, has_header=False, use_version_2=use_version_2)
    assert idl.serialize_key(key_sample, use_version_2=use_version_2) == key


@pytest.mark.parametrize("sample,same_instance,use_version_2,key", key_params)
def test_union_key_dispose(sample, same_instance, use_version_2, key):
    dp = DomainParticipant(0)
    tp = _topic(dp, type(sample))
    qos = Qos(Policy.DataRepresentation(use_cdrv0_representation=not use_version_2, use_xcdrv2_representation=use_version_2))
    dr = DataReader(dp, tp, qos=qos)
    dw = DataWriter(dp, tp, qos=qos)

    dw.write(sample)
    assert dr.take_next() == sample

    # A dispose carries only the key, the branch is irrelevant for the instance
    dw.dispose(same_instance)
    samples = dr.take(10)
    assert len(samples) == 1
    assert isinstance(samples[0], InvalidSample)
    assert type(sample).__idl__.serialize_key(samples[0].key_sample, use_version_2=use_version_2) == key


def test_union_key_sample_has_default_branch_value():
    for union in (FinalUnion, AppendableUnion):
        assert union.deserialize_key(union(b="payload").serialize_key()) == union(b="")
        assert union.deserialize_key(union(discriminator=99, value=None).serialize_key()) == union(discriminator=99, value=None)
    for union in (DefaultUnion, AppendableDefaultUnion):
        assert union.deserialize_key(union(discriminator=9, value="x").serialize_key()) == union(discriminator=9, value="")


@pytest.mark.parametrize("use_version_2", [False, True])
def test_union_without_matching_branch_keeps_discriminator(use_version_2):
    for union in (FinalUnion, AppendableUnion):
        sample = union(discriminator=99, value=None)
        assert union.deserialize(sample.serialize(use_version_2=use_version_2)) == sample
