"""Exercise cone exports on expanded word, memory and sequential circuits."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


class ConeReports(unittest.TestCase):
    def call(self, *args, net="", code=0):
        command = [EXE, "cone", *args]
        result = subprocess.run(command, input=net, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, code, (args, result.stderr))
        if code:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.strip())
        return result

    def graph(self, *args, net=""):
        result = self.call(*args, "--format", "json", "--stats", net=net)
        graph = json.loads(result.stdout)
        stats = {key: int(value) for key, value in re.findall(r"(\w+)=(\d+)", result.stderr)}
        nodes = {n["name"]: n for n in graph["nodes"]}
        edges = [(e["from"], e["to"], e["pin"]) for e in graph["edges"]]
        self.assertEqual(len(nodes), len(graph["nodes"]))
        self.assertEqual(len(set(edges)), len(edges))
        self.assertTrue(all(a in nodes and b in nodes for a, b, _ in edges))
        self.assertEqual(stats["nodes"], len(nodes))
        self.assertEqual(stats["edges"], len(edges))
        self.assertEqual(stats["roots"], sum(n["root"] for n in nodes.values()))
        self.assertEqual(stats["registers"], sum(n["kind"] == "DFF" for n in nodes.values()))
        self.assertEqual(stats["max_depth"], max(n["depth"] for n in nodes.values()))
        return nodes, edges

    def test_render_and_feedback_example(self):
        args = (EXAMPLES/"counter.ew", "--signals", "q1")
        nodes, edges = self.graph(*args)
        self.assertEqual((len(nodes), len(edges)), (6, 6))
        self.assertEqual(nodes["tick"]["half_period_ns"], 5)
        self.assertEqual(nodes["q0"]["boundary"], "register")
        self.assertNotIn("d0", nodes)
        self.assertIn(("q1", "d1", "A"), edges)
        self.assertIn(("d1", "q1", "D"), edges)
        self.assertIn("d0", self.graph(*args, "--through-registers")[0])
        dot = self.call(*args).stdout
        self.assertEqual(dot, self.call(*args, "--format", "dot").stdout)
        ids = dict(re.findall(r'^  (n\d+) \[label="([^\\"]+)\\n', dot, re.M))
        drawn = re.findall(r'^  (n\d+) -> (n\d+) \[label="([^"]+)"', dot, re.M)
        self.assertEqual(set(ids.values()), set(nodes))
        self.assertEqual([(ids[x], ids[y], pin) for x,y,pin in drawn], edges)
        picture = ET.parse(ROOT / "docs/counter-cone.svg")
        for key, count in (("node", 6), ("edge", 6)):
            self.assertEqual(sum(n.get("class") == key for n in picture.iter()), count)

    def test_storage_and_fanout(self):
        fifo = EXAMPLES/"fifo.ew"
        nodes, edges = self.graph(fifo, "--signals", "front[1]", "--captures", "--depth", "1")
        self.assertEqual(set(k for k,v in nodes.items() if v["root"]),
                         {f"front@{row}[1]" for row in range(4)})
        for row in range(4):
            storage = f"front@{row}[1]"
            self.assertTrue(nodes[storage]["hidden"])
            self.assertIn(("data[1]", storage, "D"), edges)
            self.assertIn(("tick", storage, "CLK"), edges)
        loads, fanout = self.graph(fifo, "--signals", "tick", "--fanout", "--depth", "1")
        self.assertEqual(len(fanout), 27)
        self.assertTrue(all(pin == "CLK" for _, _, pin in fanout))
        self.assertIn("front@2[1]", loads)

    def test_register_metadata_and_limited_depth(self):
        net = """input x 0
clock t 3
dff s x t init x edge falling enable x reset x 1 after 7
probe s
"""
        nodes, edges = self.graph("-", net=net)
        self.assertEqual((nodes["s"]["edge"], nodes["s"]["delay_ns"],
                          nodes["s"]["initial"], nodes["s"]["reset_value"]), ("falling", 7, "x", "1"))
        self.assertEqual(len(edges), 4)
        self.assertEqual(self.graph("-", "--depth", "0", net=net)[1], [])
        self.assertEqual(self.graph("-", "--fanout", "--depth", "0", net=net)[1], [])

    def test_helpers_and_images(self):
        piped, edges = self.graph(EXAMPLES/"pipeline.ew", "--signals", "out[3]")
        self.assertTrue(any("$" in k and n["hidden"] for k, n in piped.items()))
        self.assertEqual(piped["out[3]"]["delay_ns"], 3)
        self.assertIn(("enable", "next[3]", "S"), edges)
        self.assertIn(("shifted[3]", "next[3]", "D1"), edges)
        args = (EXAMPLES/"cpu.ew", "--signals", "instruction[7]")
        initial, _ = self.graph(*args)
        patched, _ = self.graph(*args, "--image", "instruction="+str(EXAMPLES/"skip.hex"))
        constants = lambda ns: {v["initial"] for v in ns.values() if v["kind"] == "CONST"}
        self.assertEqual(constants(initial), {"1"})
        self.assertEqual(constants(patched), {"0", "1"})

    def test_limits_and_errors(self):
        root = EXAMPLES/"counter.ew"
        for args in (("--signals", "absent"), ("--signals", "q0,q0"), ("--depth", "-1"),
                     ("--format", "csv"), ("--max-nodes", "0"), ("--captures", "--signals", "en"),
                     ("--depth", "1", "--depth", "1"), ("--fanout", "--fanout"), ("--format",)):
            with self.subTest(args=args):
                self.call(root, *args, code=2)
        self.call("-", "--captures", net="input x 1\n", code=2)
        args = (root, "--signals", "q1")
        self.assertIn("--max-nodes", self.call(*args, "--max-nodes", "5", code=2).stderr)
        self.assertEqual(self.call(*args, "--max-nodes", "6", "--quiet").stdout, "")
        self.call(*args, "--max-nodes", "5", "--quiet", code=2)

    def test_deep_chain_without_recursion(self):
        net = "input s0 0\n" + "".join(f"gate s{i+1} BUF s{i}\n" for i in range(5000))
        for root, direction in (("s5000", ()), ("s0", ("--fanout",))):
            opts = ("-", "--signals", root, "--quiet", "--stats", *direction)
            self.call(*opts, net=net, code=2)
            self.assertIn("max_depth=5000", self.call(*opts, "--max-nodes", "5001", net=net).stderr)


if __name__ == "__main__":
    EXE = Path(sys.argv.pop()).resolve(strict=True)
    unittest.main()
