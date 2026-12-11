import pytest
from saichallenger.common.sai import Sai
from saichallenger.common.sai_data import SaiObjType

NULL_OID = "oid:0x0"


@pytest.fixture(scope="module", autouse=True)
def skip_all(testbed_instance):
    testbed = testbed_instance
    if testbed is not None and len(testbed.phy) != 1:
        pytest.skip('invalid for "{}" testbed'.format(testbed.name))


def port_serdes_id(phy, port_oid):
    status, data = phy.get(
        port_oid,
        ["SAI_PORT_ATTR_PORT_SERDES_ID"],
        do_assert=False,
    )
    if status == "SAI_STATUS_SUCCESS" and data.oid() != NULL_OID:
        return data.oid()
    return NULL_OID


def replace_port_serdes(phy, port_oid, extra_attrs=None):
    existing = port_serdes_id(phy, port_oid)
    if existing != NULL_OID:
        phy.remove(existing)
    attrs = ["SAI_PORT_SERDES_ATTR_PORT_ID", port_oid]
    if extra_attrs:
        attrs.extend(extra_attrs)
    return phy.create(SaiObjType.PORT_SERDES, attrs)


def ensure_port_serdes(phy, port_oid):
    """Return (serdes_oid, created). Reuse an implicit SerDes when the port already has one."""
    existing = port_serdes_id(phy, port_oid)
    if existing != NULL_OID:
        return existing, False
    return replace_port_serdes(phy, port_oid), True


@pytest.fixture
def port_serdes_oid(phy):
    serdes_oid, created = ensure_port_serdes(phy, phy.port_oids[0])
    yield serdes_oid
    if created:
        phy.remove(serdes_oid)


def find_port_by_lane_count(phy, lane_count):
    for port_oid in phy.port_oids:
        status, data = phy.get_by_type(
            port_oid,
            "SAI_PORT_ATTR_HW_LANE_LIST",
            "sai_u32_list_t",
            do_assert=False,
        )

        if status == "SAI_STATUS_SUCCESS":
            lanes = data.to_list()
            if len(lanes) == lane_count:
                return port_oid

    pytest.skip(f"PHY does not have a {lane_count}-lane port")


UNSUPPORTED_GET_ATTRS = {
    "SAI_PORT_SERDES_ATTR_CUSTOM_COLLECTION",
    "SAI_PORT_SERDES_ATTR_RX_FFE_TAPS_LIST",
    "SAI_PORT_SERDES_ATTR_TX_FIR_TAPS_LIST",
    "SAI_PORT_SERDES_ATTR_RX_DFE_TAPS_LIST",
}

port_serdes_attrs = [
    (attr, attr_type)
    for attr, attr_type in Sai.get_obj_attrs(SaiObjType.PORT_SERDES)
    if attr not in UNSUPPORTED_GET_ATTRS
]

@pytest.mark.parametrize(
    "attr,attr_type",
    port_serdes_attrs,
)
def test_get_attr(phy, port_serdes_oid, attr, attr_type):
    status, _ = phy.get_by_type(
        port_serdes_oid,
        attr,
        attr_type,
        do_assert=False,
    )
    phy.assert_status_success(status)


def test_initial_port_serdes_id(phy):
    for port_oid in phy.port_oids:
        serdes_oid = port_serdes_id(phy, port_oid)
        if serdes_oid == NULL_OID:
            continue
        assert phy.get(
            serdes_oid,
            ["SAI_PORT_SERDES_ATTR_PORT_ID"],
        ).oid() == port_oid


@pytest.mark.parametrize("lane_count", [1, 2, 4])
def test_create_get_remove_port_serdes(phy, lane_count):
    port_oid = find_port_by_lane_count(phy, lane_count)

    existing = port_serdes_id(phy, port_oid)
    if existing != NULL_OID:
        assert phy.get(
            existing,
            ["SAI_PORT_SERDES_ATTR_PORT_ID"],
        ).oid() == port_oid
        assert phy.get(
            port_oid,
            ["SAI_PORT_ATTR_PORT_SERDES_ID"],
        ).oid() == existing
        status = phy.remove(existing, do_assert=False)
        assert status == "SAI_STATUS_SUCCESS"
        assert port_serdes_id(phy, port_oid) == NULL_OID

    serdes_oid = replace_port_serdes(phy, port_oid)

    try:
        # SERDES points to its port.
        assert phy.get(
            serdes_oid,
            ["SAI_PORT_SERDES_ATTR_PORT_ID"],
        ).oid() == port_oid

        # Port points back to its SERDES.
        assert phy.get(
            port_oid,
            ["SAI_PORT_ATTR_PORT_SERDES_ID"],
        ).oid() == serdes_oid
    finally:
        status = phy.remove(serdes_oid, do_assert=False)
        assert status == "SAI_STATUS_SUCCESS"

    # Removing SERDES must clear the port back-reference.
    assert port_serdes_id(phy, port_oid) == NULL_OID


@pytest.mark.xfail(
    reason="PORT_SERDES creation succeeds without the mandatory PORT_ID attribute",
    strict=True,
)
def test_create_port_serdes_without_port_id_fails(phy):
    status, oid = phy.create(
        SaiObjType.PORT_SERDES,
        [],
        do_assert=False,
    )

    try:
        assert status == "SAI_STATUS_MANDATORY_ATTRIBUTE_MISSING"
    finally:
        if status == "SAI_STATUS_SUCCESS":
            phy.remove(oid, do_assert=False)


def test_create_port_serdes_with_invalid_port_id_fails(phy):
    status, oid = phy.create(
        SaiObjType.PORT_SERDES,
        [
            "SAI_PORT_SERDES_ATTR_PORT_ID", NULL_OID,
        ],
        do_assert=False,
    )

    try:
        assert status in (
            "SAI_STATUS_INVALID_OBJECT_ID",
            "SAI_STATUS_INVALID_ATTR_VALUE_0",
        )
    finally:
        if status == "SAI_STATUS_SUCCESS":
            phy.remove(oid, do_assert=False)


def test_create_second_serdes_for_same_port_fails(phy):
    port_oid = phy.port_oids[0]

    first_serdes_oid = port_serdes_id(phy, port_oid)
    if first_serdes_oid == NULL_OID:
        first_serdes_oid = replace_port_serdes(phy, port_oid)

    status = None
    second_serdes_oid = None
    try:
        status, second_serdes_oid = phy.create(
            SaiObjType.PORT_SERDES,
            [
                "SAI_PORT_SERDES_ATTR_PORT_ID", port_oid,
            ],
            do_assert=False,
        )

        assert status == "SAI_STATUS_OBJECT_IN_USE"
        assert phy.get(
            port_oid,
            ["SAI_PORT_ATTR_PORT_SERDES_ID"],
        ).oid() == first_serdes_oid
    finally:
        if status == "SAI_STATUS_SUCCESS" and second_serdes_oid is not None:
            phy.remove(second_serdes_oid, do_assert=False)
        phy.remove(first_serdes_oid)

    assert port_serdes_id(phy, port_oid) == NULL_OID


def test_set_port_id_after_serdes_create_fails(phy):
    if len(phy.port_oids) < 2:
        pytest.skip("PHY does not have at least two ports")

    port_oid = phy.port_oids[0]
    another_port_oid = phy.port_oids[1]

    serdes_oid, created = ensure_port_serdes(phy, port_oid)

    try:
        status = phy.set(
            serdes_oid,
            [
                "SAI_PORT_SERDES_ATTR_PORT_ID", another_port_oid,
            ],
            do_assert=False,
        )

        assert status == "SAI_STATUS_INVALID_ATTRIBUTE_0"
        assert phy.get(
            serdes_oid,
            ["SAI_PORT_SERDES_ATTR_PORT_ID"],
        ).oid() == port_oid
    finally:
        if created:
            phy.remove(serdes_oid)


def test_set_create_only_lane_attribute_fails(phy):
    port_oid = phy.port_oids[0]

    status, data = phy.get_by_type(
        port_oid,
        "SAI_PORT_ATTR_HW_LANE_LIST",
        "sai_u32_list_t",
        do_assert=False,
    )
    assert status == "SAI_STATUS_SUCCESS"
    lane_count = len(data.to_list())

    serdes_oid, created = ensure_port_serdes(phy, port_oid)

    try:
        status = phy.set(
            serdes_oid,
            [
                "SAI_PORT_SERDES_ATTR_TX_FIR_MAIN",
                phy.make_list(lane_count, "10"),
            ],
            do_assert=False,
        )

        assert status == "SAI_STATUS_INVALID_ATTRIBUTE_0"
    finally:
        if created:
            phy.remove(serdes_oid)


def test_remove_port_referenced_by_serdes_fails(phy):
    used_lanes = set()
    for existing_port_oid in phy.port_oids:
        status, data = phy.get_by_type(
            existing_port_oid,
            "SAI_PORT_ATTR_HW_LANE_LIST",
            "sai_u32_list_t",
            do_assert=False,
        )
        if status == "SAI_STATUS_SUCCESS":
            used_lanes.update(int(lane) for lane in data.to_list())
    if not used_lanes:
        pytest.skip("PHY ports have no hardware lanes")

    template = phy.port_oids[0]
    port_oid = phy.create(
        SaiObjType.PORT,
        [
            "SAI_PORT_ATTR_HW_LANE_LIST",
            phy.make_list(1, str(max(used_lanes) + 1)),
            "SAI_PORT_ATTR_SPEED",
            phy.get(template, ["SAI_PORT_ATTR_SPEED"]).value(),
            "SAI_PORT_ATTR_AUTO_NEG_MODE",
            phy.get(template, ["SAI_PORT_ATTR_AUTO_NEG_MODE"]).value(),
            "SAI_PORT_ATTR_FEC_MODE",
            phy.get(template, ["SAI_PORT_ATTR_FEC_MODE"]).value(),
        ],
    )

    serdes_oid = port_serdes_id(phy, port_oid)
    try:
        if serdes_oid == NULL_OID:
            serdes_oid = replace_port_serdes(phy, port_oid)

        status = phy.remove(port_oid, do_assert=False)
        assert status == "SAI_STATUS_OBJECT_IN_USE"
    finally:
        if serdes_oid != NULL_OID:
            phy.remove(serdes_oid, do_assert=False)
        phy.remove(port_oid, do_assert=False)
