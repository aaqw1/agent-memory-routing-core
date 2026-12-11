"""The swappable folders: planners, systems and domains are found by name, and old paths still work."""
import unittest

from agent_core import Planner, llm_planners


class PlannerFolderTest(unittest.TestCase):
    def test_a_planner_is_loaded_by_its_name(self):
        self.assertEqual(["claude", "jev"], llm_planners.names())
        planner = llm_planners.load("jev", api_key="placeholder", model="some-model")
        self.assertEqual("some-model", planner.model)
        self.assertTrue(callable(planner.plan))

    def test_a_name_cannot_reach_outside_the_folder(self):
        for name in ("nosuch", "../jev", "agent_core.agent", "jev.py", "os", "", "Jev", None):
            with self.assertRaises(ValueError, msg=repr(name)) as caught:
                llm_planners.load(name)
            self.assertIn("claude, jev", str(caught.exception))        # the refusal says what does exist

    def test_the_old_import_paths_are_the_same_objects(self):
        import agent_core.claude
        import agent_core.jev
        import agent_core.llm
        import agent_core.llm_planners.claude as claude
        import agent_core.llm_planners.jev as jev
        from agent_core.memory import injected_memory

        self.assertIs(jev, agent_core.jev)                  # one module: patching one name patches the other
        self.assertIs(claude, agent_core.claude)
        self.assertIs(Planner, agent_core.llm.Planner)
        self.assertIs(injected_memory, agent_core.llm.injected_memory)


if __name__ == "__main__":
    unittest.main()
