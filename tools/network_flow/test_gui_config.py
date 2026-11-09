"""Meaningful layout-preservation checks for the persistent GUI installer."""

import unittest
import gui_config

TEMPLATE = '''<?xml version="1.0"?>
<!-- Keep this user's layout and all existing plugins verbatim. -->
<window><width>1280</width><height>900</height></window>
<plugin filename="MinimalScene" name="3D View"><camera_pose>1 2 3 0 0 0</camera_pose></plugin>
<plugin filename="WorldControl" name="World control"/>
'''


class GuiConfigTests(unittest.TestCase):
    def test_install_preserves_all_existing_content_and_is_idempotent(self):
        installed, status = gui_config.add_plugin_block(TEMPLATE)
        self.assertEqual(status, "installed")
        self.assertTrue(installed.startswith(TEMPLATE))
        plugins = list(gui_config._parse_config(installed).iter("plugin"))
        self.assertEqual([p.attrib["filename"] for p in plugins],
                         ["MinimalScene", "WorldControl", "NetworkFlowPlugin"])
        self.assertEqual(gui_config.add_plugin_block(installed), (installed, "already_managed"))

    def test_uninstall_preserves_later_user_edits_and_original_newlines(self):
        for original in [TEMPLATE, TEMPLATE.rstrip("\n"), "\ufeff" + TEMPLATE]:
            with self.subTest(original=original[-4:]):
                installed, _ = gui_config.add_plugin_block(original)
                user_edit = '<plugin filename="UserPlugin"/>'
                result, status = gui_config.remove_plugin_block(installed + user_edit)
                self.assertEqual(status, "uninstalled")
                self.assertEqual(result, original + user_edit)

    def test_manual_entry_is_not_duplicated_or_removed(self):
        for filename in ["NetworkFlowPlugin", "libNetworkFlowPlugin.so", "/opt/plugins/libNetworkFlowPlugin.so"]:
            original = TEMPLATE + f'<plugin filename="{filename}"/>'
            self.assertEqual(gui_config.add_plugin_block(original), (original, "already_present"))
            self.assertEqual(gui_config.remove_plugin_block(original), (original, "not_managed"))

    def test_invalid_xml_and_damaged_markers_are_rejected(self):
        for content in [TEMPLATE + "<plugin>", TEMPLATE + gui_config.BEGIN,
                        TEMPLATE + gui_config.END + gui_config.BEGIN,
                        TEMPLATE + gui_config.BEGIN * 2 + gui_config.END]:
            with self.subTest(content=content[-60:]):
                with self.assertRaises(ValueError):
                    gui_config.add_plugin_block(content)
                with self.assertRaises(ValueError):
                    gui_config.remove_plugin_block(content)


if __name__ == "__main__":
    unittest.main()
