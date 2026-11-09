import unittest

from attached_gui import gazebo_kind


class GuiProcessTests(unittest.TestCase):
    def test_combined_launch_children(self):
        self.assertEqual(gazebo_kind("ign gazebo gui"), "gui")
        self.assertEqual(gazebo_kind("ign gazebo server"), "server")

    def test_gui_only_retains_full_cli_title(self):
        self.assertEqual(gazebo_kind("ign gazebo -g -v 3 --gui-config /root/gui.config   "), "gui")
        self.assertEqual(gazebo_kind("ign gazebo --gui-config /root/gui.config -g"), "gui")

    def test_server_flag_wins_and_parent_is_not_counted_twice(self):
        self.assertEqual(gazebo_kind("ign gazebo -g -s"), "server")
        self.assertIsNone(gazebo_kind("ign gazebo -r warehouse.sdf"))
        self.assertIsNone(gazebo_kind("python3 -c ign gazebo -g"))


if __name__ == "__main__":
    unittest.main()
