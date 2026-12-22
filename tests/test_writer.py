from dataclasses import dataclass
import pytest
import random

import cyclonedds.pub
from cyclonedds.core import DDSException
from cyclonedds.domain import DomainParticipant
from cyclonedds.topic import Topic
from cyclonedds.pub import Publisher, DataWriter
from cyclonedds.util import duration, isgoodentity
from cyclonedds.sub import DataReader
from cyclonedds.core import Qos, Policy
from cyclonedds.idl import IdlStruct
from cyclonedds.idl.annotations import keylist

from support_modules.testtopics import Message, MessageKeyed


@dataclass
@keylist(["name"])
class PaddedKey(IdlStruct):
    name: str


def test_initialize_writer():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    assert isgoodentity(dw)


def test_writeto_writer():
    dp = DomainParticipant(0)
    tp = Topic(dp, "Message", Message)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    msg = Message(
        message="TestMessage"
    )

    dw.write(msg)
    assert dw.wait_for_acks(duration(seconds=1)) is True


def test_wait_for_acks_timeout(common_setup, mocker):
    writer = common_setup.dw
    mocker.patch.object(writer, "_wait_for_acks", return_value=DDSException.DDS_RETCODE_TIMEOUT)

    assert writer.wait_for_acks(0) is False


def test_wait_for_acks_negative_timeout(common_setup):
    with pytest.raises(DDSException) as exc:
        common_setup.dw.wait_for_acks(-1)
    assert exc.value.code == DDSException.DDS_RETCODE_BAD_PARAMETER


def test_writer_instance():
    dp = DomainParticipant(0)
    tp = Topic(dp, "MessageKeyed", MessageKeyed)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    msg = MessageKeyed(user_id=1, message="Hello")

    handle = dw.register_instance(msg)
    assert handle > 0
    dw.write(msg)
    dw.unregister_instance(msg)


def test_writer_instance_handle():
    dp = DomainParticipant(0)
    tp = Topic(dp, "MessageKeyed", MessageKeyed)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    msg = MessageKeyed(user_id=1, message="Hello")

    handle = dw.register_instance(msg)
    assert handle > 0
    dw.write(msg)
    dw.unregister_instance_handle(handle)


def test_writer_writedispose():
    dp = DomainParticipant(0)
    tp = Topic(dp, "MessageKeyed", MessageKeyed)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    msg = MessageKeyed(user_id=1, message="Hello")

    dw.write_dispose(msg)


def test_writer_lookup():
    dp = DomainParticipant(0)
    tp = Topic(dp, "MessageKeyed", MessageKeyed)
    pub = Publisher(dp)
    dw = DataWriter(pub, tp)

    keymsg1 = MessageKeyed(user_id=1000, message="Hello!")
    keymsg2 = MessageKeyed(user_id=2000, message="Hello!")
    assert None == dw.lookup_instance(keymsg1)
    assert None == dw.lookup_instance(keymsg2)
    handle1 = dw.register_instance(keymsg1)
    handle2 = dw.register_instance(keymsg2)
    assert handle1 > 0 and handle2 > 0 and handle1 != handle2
    assert handle1 == dw.lookup_instance(keymsg1)
    assert handle2 == dw.lookup_instance(keymsg2)


def test_get_matched_subscriptions():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"Message{random.randint(1000000,9999999)}", Message)
    dw = DataWriter(dp, tp)

    rand_dr = random.randint(0, 20)
    dr = []
    for i in range(rand_dr):
        dr.append(DataReader(dp, tp))

    matched = dw.get_matched_subscriptions()
    assert len(matched) == rand_dr


def test_get_matched_subscription_data():
    dp = DomainParticipant(0)
    tp = Topic(dp, f"Message{random.randint(1000000,9999999)}", Message)
    dr = DataReader(dp, tp)
    dw = DataWriter(dp, tp)

    matched_handles = dw.get_matched_subscriptions()
    for handle in matched_handles:
        matched_data = dw.get_matched_subscription_data(handle)
        print(f"matched data = {matched_data.key}")
        assert matched_data is not None


@pytest.mark.parametrize("use_version_2", [False, True])
@pytest.mark.parametrize("length", range(4))
def test_writer_records_padding(monkeypatch, use_version_2, length):
    # The data is padded to a multiple of 4 bytes, the reader finds the number of padding bytes in the header
    sent = {}
    for name in ("write", "write_ts", "writedispose", "writedispose_ts", "dispose", "dispose_ts", "register_instance",
                 "unregister_instance", "unregister_instance_ts", "lookup_instance"):
        def capture(ref, data, *timestamp, name=name):
            sent[name] = data
            return 1
        monkeypatch.setattr(cyclonedds.pub, f"ddspy_{name}", capture)

    representation = Policy.DataRepresentation(use_cdrv0_representation=not use_version_2, use_xcdrv2_representation=use_version_2)
    dp = DomainParticipant(0)
    dw = DataWriter(dp, Topic(dp, "PaddedKey", PaddedKey), qos=Qos(representation))
    sample = PaddedKey("x" * length)

    dw.write(sample)
    dw.write(sample, 1)
    dw.write_dispose(sample)
    dw.write_dispose(sample, 1)
    dw.dispose(sample)
    dw.dispose(sample, 1)
    dw.register_instance(sample)
    dw.unregister_instance(sample)
    dw.unregister_instance(sample, 1)
    dw.lookup_instance(sample)

    assert len(sent) == 10
    for name, data in sent.items():
        serialize = sample.serialize if name.startswith("write") else sample.serialize_key
        expected = serialize(use_version_2=use_version_2)
        padding = data[3] & 3
        assert len(data) % 4 == 0
        assert padding == -len(expected) % 4
        assert data[:3] == expected[:3]
        assert data[4:] == expected[4:] + b"\0" * padding
