from dataclasses import dataclass
import random

import pytest

from cyclonedds.domain import Domain, DomainParticipant
from cyclonedds.idl import IdlStruct, IdlUnion
from cyclonedds.idl.annotations import final, mutable
from cyclonedds.idl.types import case, int32
from cyclonedds.internal import InvalidSample
from cyclonedds.topic import Topic
from cyclonedds.sub import Subscriber, DataReader
from cyclonedds.pub import Publisher, DataWriter
from cyclonedds.util import duration, isgoodentity
from cyclonedds.core import Qos, Policy

from support_modules.testtopics import Message, MessageKeyed


@dataclass
@mutable
class KeylessMutable(IdlStruct):
    value: int = 0


def test_reader_initialize():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    assert isgoodentity(dr)

def test_reader_initialize_direct():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    dr = DataReader(dp, tp)

    assert isgoodentity(dr)


def test_reader_read():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message__DONOTPUBLISH", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    assert len(dr.read()) == 0


def test_reader_take():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message__DONOTPUBLISH", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    assert len(dr.take()) == 0


def test_reader_waitforhistoricaldata():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message__DONOTPUBLISH", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    assert dr.wait_for_historical_data(duration(milliseconds=5))


def test_reader_resizebuffer():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message__DONOTPUBLISH", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    assert len(dr.read(N=100)) == 0
    assert len(dr.read(N=200)) == 0
    assert len(dr.read(N=100)) == 0


def test_reader_invalid():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message__DONOTPUBLISH", Message)
    sub = Subscriber(dp)
    dr = DataReader(sub, tp)

    with pytest.raises(TypeError):
        dr.read(-1)

    with pytest.raises(TypeError):
        dr.take(-1)


def test_reader_keyless_mutable_dispose():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"KeylessMutable{random.randint(1000000,9999999)}", KeylessMutable)
    dr = DataReader(dp, tp)
    dw = DataWriter(dp, tp)
    msg = KeylessMutable(value=42)

    dw.write(msg)
    assert dr.take_next() == msg

    dw.dispose(msg)
    samples = dr.take()
    assert len(samples) == 1
    assert isinstance(samples[0], InvalidSample)
    assert samples[0].key_sample == KeylessMutable()


@final
class KeylessUnion(IdlUnion, discriminator=int32):
    a: case[0, int32]
    b: case[1, int32]


def test_reader_keyless_union_dispose():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"KeylessUnion{random.randint(1000000,9999999)}", KeylessUnion)
    dr = DataReader(dp, tp)
    dw = DataWriter(dp, tp)

    # All samples of a keyless topic belong to the same instance
    dw.write(KeylessUnion(a=1))
    dw.write(KeylessUnion(b=2))
    assert dr.take(10) == [KeylessUnion(b=2)]

    dw.dispose(KeylessUnion(b=2))
    samples = dr.take()
    assert len(samples) == 1
    assert isinstance(samples[0], InvalidSample)


def test_reader_many_instances():
    dp = DomainParticipant(0)
    tp = Topic(dp, "MessageKeyed", MessageKeyed)
    sub = Subscriber(dp)
    pub = Publisher(dp)
    dr = DataReader(sub, tp)
    dw = DataWriter(pub, tp)

    for i in range(50): # use a value which exceeds ddsc hopscotch buffer size
        msg = MessageKeyed(i, "Hello")
        dw.write(msg)
        assert dr.read_next() == msg


def test_reader_readnext_takenext():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    sub = Subscriber(dp)
    pub = Publisher(dp)
    dr = DataReader(sub, tp)
    dw = DataWriter(pub, tp)

    msg = Message("Hello")
    dw.write(msg)

    assert dr.read_next() == msg
    assert dr.read_next() is None
    dw.write(msg)
    assert dr.take_next() == msg
    assert dr.take_next() is None


def test_reader_readiter():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    sub = Subscriber(dp)
    pub = Publisher(dp)
    dr = DataReader(sub, tp)
    dw = DataWriter(pub, tp)

    msg = Message("Hello")
    dw.write(msg)

    read = False

    for msgr in dr.read_iter(timeout=duration(milliseconds=10)):
        assert not read
        assert msg == msgr
        read = True


def test_reader_takeiter():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    sub = Subscriber(dp)
    pub = Publisher(dp)
    dr = DataReader(sub, tp)
    dw = DataWriter(pub, tp)

    msg = Message("Hello")
    dw.write(msg)

    read = False

    for msgr in dr.take_iter(timeout=duration(milliseconds=10)):
        assert not read
        assert msg == msgr
        read = True


def _make_reader_without_saving_deps():
    tp = Topic(DomainParticipant(0), "Message", Message)
    return DataReader(Subscriber(tp.participant), tp)


def test_reader_keepalive_parents():
    dr = _make_reader_without_saving_deps()

    msg = Message("Hello")
    dw = DataWriter(dr.participant, dr.topic)
    dw.write(msg)

    assert dr.read_next() == msg


def test_reader_wrong_usage_errors():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    sub = Subscriber(dp)
    pub = Publisher(dp)

    with pytest.raises(TypeError):
        DataReader(False, tp)

    with pytest.raises(TypeError):
        DataReader(sub, False)

    with pytest.raises(TypeError):
        DataReader(pub, tp)

    with pytest.raises(TypeError):
        DataReader(dp, tp, qos=False)

    with pytest.raises(TypeError):
        DataReader(dp, tp, listener=False)


def test_get_matched_publications():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"Message{random.randint(1000000,9999999)}", Message)
    dr = DataReader(dp, tp)

    rand_dw = random.randint(0, 20)
    dw = []
    for i in range(rand_dw):
        dw.append(DataWriter(dp, tp))

    matched = dr.get_matched_publications()
    assert len(matched) == rand_dw


def test_get_matched_publication_data():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"Message{random.randint(1000000,9999999)}", Message)
    dr = DataReader(dp, tp)
    dw = DataWriter(dp, tp)

    matched_handles = dr.get_matched_publications()
    for handle in matched_handles:
        matched_data = dr.get_matched_publication_data(handle)
        assert matched_data is not None
