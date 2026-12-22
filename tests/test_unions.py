import pytest

from cyclonedds.idl import IdlUnion, types


class A(IdlUnion, discriminator=types.uint8):
    f1: types.case[1, types.uint8]
    f2: types.default[types.uint16]


def test_union_not_equal():
    # Even though these both map to the default case
    # The very "thoughtful" XTypes API maps these to type kinds without case
    # Which is very nice...
    assert A(discriminator=3, value=1) != A(discriminator=2, value=1)


def test_union_without_default_may_cover_all_values():
    class Bool(IdlUnion, discriminator=bool):
        a: types.case[False, types.int32]
        b: types.case[True, str]

    class Octet(IdlUnion, discriminator=types.uint8):
        a: types.case[[*range(256)], types.int32]

    class Int8(IdlUnion, discriminator=types.int8):
        a: types.case[[*range(-128, 128)], types.int32]

    for union, discriminator in ((Bool, False), (Octet, 0), (Int8, 0)):
        union.__idl__.populate()
        assert union.__idl__.v2_machine.default_initialize() == union(discriminator=discriminator, value=0)
        assert union.deserialize(union(a=5).serialize()) == union(a=5)


def test_union_with_default_and_all_values_covered():
    with pytest.raises(TypeError):
        class Bool(IdlUnion, discriminator=bool):
            a: types.case[[False, True], types.int32]
            b: types.default[str]
