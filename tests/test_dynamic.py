from dataclasses import dataclass
import pytest

import cyclonedds.internal
from cyclonedds.dynamic import get_types_for_typeid
from cyclonedds.domain import DomainParticipant
from cyclonedds.topic import Topic
from cyclonedds.pub import DataWriter
from cyclonedds.sub import DataReader
from cyclonedds.util import duration
from cyclonedds.idl import IdlStruct, IdlUnion, annotations as annotate, types as pt

from support_modules.test_fullxcdr2_classes import XBitmask, XEnum, XStruct, XUnion


if not cyclonedds.internal.feature_type_discovery:
    pytest.skip("Skipping tests that have to do with dynamic typing since type discovery is disabled.", allow_module_level=True)


def test_dynamic_subscribe(common_setup):
    type_id = common_setup.tp.data_type.__idl__.get_type_id()

    dp = DomainParticipant(common_setup.dp.domain_id)
    datatype, _ = get_types_for_typeid(dp, type_id, duration(seconds=1))
    assert datatype

    tp = Topic(dp, common_setup.tp.name, datatype)
    dr = DataReader(dp, tp)

    common_setup.dw.write(common_setup.msg)

    assert dr.read()[0].message == common_setup.msg.message


def test_dynamic_subscribe_complex():
    dp = DomainParticipant()
    tp = Topic(dp, 'DynTest', XStruct)
    wr = DataWriter(dp, tp)

    type_id = XStruct.__idl__.get_type_id()
    datatype, tmap = get_types_for_typeid(dp, type_id, duration(seconds=1))
    assert datatype
    assert datatype.__idl__.get_type_id() == XStruct.__idl__.get_type_id()

    tp = Topic(dp, 'DynTest', datatype)
    dr = DataReader(dp, tp)

    wr.write(XStruct(A=XUnion(A=XEnum.V1), k=1))

    assert dr.read()[0].k == 1



def test_dynamic_publish_complex():
    dp = DomainParticipant()
    tp = Topic(dp, 'DynTest', XStruct)
    rd = DataReader(dp, tp)

    type_id = XStruct.__idl__.get_type_id()
    datatype, tmap = get_types_for_typeid(dp, type_id, duration(seconds=1))
    assert datatype
    assert datatype.__idl__.get_type_id() == XStruct.__idl__.get_type_id()

    tp = Topic(dp, 'DynTest', datatype)
    wr = DataWriter(dp, tp)

    wr.write(datatype(A=tmap['XUnion'](A=tmap['XEnum'].V1), k=1))

    assert rd.read()[0].k == 1


def test_dynamic_repeated_typedef_array():
    arrtype = pt.typedef["arrtype", pt.array[int, 2]]

    @dataclass
    class Foo(IdlStruct):
        foo: arrtype
        bar: arrtype

    dp = DomainParticipant()
    tp = Topic(dp, "DynTest", Foo)
    rd = DataReader(dp, tp)

    d, w = get_types_for_typeid(dp, Foo.__idl__.get_type_id(), duration(seconds=1))
    tp2 = Topic(dp, "DynTest", d)
    wr = DataWriter(dp, tp2)

    wr.write(d([1,2], [1,2]))
    assert rd.read()[0].foo[0] == 1



@dataclass
@annotate.mutable
class HashIdStruct(IdlStruct, typename="kwtest.HashId"):
    _class: pt.int32
    annotate.member_name("_class", "class")
    annotate.member_hash_id("_class")
    bar: pt.int32
    annotate.member_hash_id("bar", "foo")


@annotate.final
class MemberIdUnion(IdlUnion, discriminator=pt.int32, typename="kwtest.MemberIdUnion"):
    _value: pt.case[0, pt.int32]
    annotate.member_name("_value", "value")
    annotate.member_id("_value", 7)
    _from: pt.case[1, pt.int32]
    annotate.member_name("_from", "from")
    annotate.member_hash_id("_from")
    bar: pt.case[2, pt.int32]
    annotate.member_hash_id("bar", "foo")
    plain: pt.case[3, pt.int32]


# The complete TypeIdentifiers are those idlc -l c generates for the equivalent
# IDL types in test_keyword_member_names.py, i.e. what a C writer advertises.
@pytest.mark.parametrize("original,sample,c_complete_id", [
    (HashIdStruct, {"_class": 1, "bar": 2}, "6dcc04a88fec76c6bbbabf10adb7"),
    (MemberIdUnion, {"bar": 2}, "01961c87612bf1cb17fdc759fe09"),
])
def test_dynamic_type_keeps_hashid(original, sample, c_complete_id):
    dp = DomainParticipant()
    topic_name = f"DynTestHashId{original.__name__}"
    rd = DataReader(dp, Topic(dp, topic_name, original))

    type_id = original.__idl__.get_type_id()
    assert bytes(type_id.value).hex() == c_complete_id

    datatype, _ = get_types_for_typeid(dp, type_id, duration(seconds=1))
    assert datatype.__idl__.get_type_id() == type_id

    wr = DataWriter(dp, Topic(dp, topic_name, datatype))
    wr.write(datatype(**sample))
    assert rd.read()[0] == original(**sample)
