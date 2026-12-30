from django.test import SimpleTestCase

from netbox_oxidized_sync.ip_addresses import extract_addresses


def hosts(slug, configuration):
    result = extract_addresses(slug, configuration)
    return {(item.interface, item.address, item.vrf, item.secondary) for item in result.addresses}, result


class InterfaceAddressParserTests(SimpleTestCase):
    def test_zte_reads_management_and_vlan_and_ignores_routes(self):
        configuration = """
interface mng1
  ip address 10.200.0.2 255.255.255.0
!
interface vlan 300
  ip address 10.10.30.1 255.255.255.0
  ip address 10.10.30.2 255.255.255.0 secondary
!
ip route 0.0.0.0 0.0.0.0 10.200.0.1
snmp-server host 10.200.0.10
ntp server 10.200.0.11
"""
        found, result = hosts("zte-zxa10-c320", configuration)
        self.assertEqual(
            found,
            {
                ("mng1", "10.200.0.2/24", "", False),
                ("vlan300", "10.10.30.1/24", "", False),
                ("vlan300", "10.10.30.2/24", "", True),
            },
        )
        self.assertTrue(result.complete)

    def test_zte_no_ip_address_removes_previous_value(self):
        configuration = """
interface vlan100
  ip address 10.0.0.1 255.255.255.0
  no ip address
!
"""
        found, _ = hosts("zte-c300", configuration)
        self.assertEqual(found, set())

    def test_c620_mgmt_eth_defaults_to_vrf_mng(self):
        configuration = """
interface mgmt_eth
  ip address 192.168.20.77 255.255.255.0
!
interface vlan 300
  ip vrf forwarding customer
  ip address 10.200.0.2 255.255.255.0
!
"""
        found, _ = hosts("zte-zxa10-c620", configuration)
        self.assertEqual(
            found,
            {
                ("mgmt_eth", "192.168.20.77/24", "mng", False),
                ("vlan300", "10.200.0.2/24", "customer", False),
            },
        )

    def test_huawei_reads_sub_ipv6_and_vpn_instance(self):
        configuration = """
interface Vlanif100
 ip binding vpn-instance MGMT
 ip address 10.1.1.1 255.255.255.0
 ip address 10.1.1.2 255.255.255.0 sub
 ipv6 address 2001:db8::1/64
#
interface LoopBack0
 ip address 10.0.0.1 255.255.255.255
#
interface GigabitEthernet0/0/1
 ip address dhcp
#
ip route-static 0.0.0.0 0.0.0.0 10.1.1.254
"""
        found, result = hosts("huawei-s6720-32x-li-32s-ac", configuration)
        self.assertEqual(
            found,
            {
                ("Vlanif100", "10.1.1.1/24", "MGMT", False),
                ("Vlanif100", "10.1.1.2/24", "MGMT", True),
                ("Vlanif100", "2001:db8::1/64", "MGMT", False),
                ("LoopBack0", "10.0.0.1/32", "", False),
            },
        )
        self.assertIn("DHCP", result.warning)

    def test_bdcom_and_cdata_canonical_names(self):
        bdcom = """
interface vlan 11
 ip address 192.168.1.3 255.255.255.0
!
interface supervlan 1
 ip address 192.168.9.1 255.255.255.0
!
"""
        found, _ = hosts("bdcom-p3310c", bdcom)
        self.assertEqual(
            found,
            {("vlan11", "192.168.1.3/24", "", False), ("supervlan1", "192.168.9.1/24", "", False)},
        )
        cdata = """
interface mgmt
 ip address 192.168.5.100 24
!
interface vlanif 100
 ip address 192.168.2.100 255.255.255.0
!
"""
        found, _ = hosts("c-data-fd1204s-r2-dap", cdata)
        self.assertEqual(
            found,
            {("mgmt", "192.168.5.100/24", "", False), ("vlanif100", "192.168.2.100/24", "", False)},
        )

    def test_dlink_cidr_mask_and_ipv6(self):
        configuration = """
config ipif System ipaddress 192.0.2.33/24 vlan default
config ipif Mgm ipaddress 192.0.2.40 255.255.255.0
config ipif System ipv6 ipv6address 2001:db8::33/64
config ipif System dhcp
"""
        found, result = hosts("d-link-des-1210-26-me", configuration)
        self.assertIn(("System", "192.0.2.33/24", "", False), found)
        self.assertIn(("Mgm", "192.0.2.40/24", "", False), found)
        self.assertIn(("System", "2001:db8::33/64", "", False), found)
        self.assertIn("DHCP", result.warning)

    def test_link_local_and_foreign_addresses_are_ignored(self):
        configuration = """
interface Vlanif10
 ipv6 address fe80::1/64
 ip address 10.8.8.1 255.255.255.0
#
logging host 10.9.9.9
"""
        found, _ = hosts("huawei-s5320-28x-si-ac", configuration)
        self.assertEqual(found, {("Vlanif10", "10.8.8.1/24", "", False)})

    def test_unsupported_dlink_warns(self):
        result = extract_addresses("d-link-dgs-3630-28sc", "interface vlan 1")
        self.assertFalse(result.supported)
        self.assertTrue(result.warning)
