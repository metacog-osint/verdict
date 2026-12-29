"""The shared time display says the year of a time outside the current year."""
import json
import subprocess
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
JS = r"""
const fs=require('fs'),vm=require('vm');const NOW=Date.parse(process.argv[2]);
class D extends Date{constructor(...a){a.length?super(...a):super(NOW);}static now(){return NOW;}}
const w={addEventListener(){}},c=vm.createContext({window:w,document:{cookie:'',addEventListener(){}},location:{hostname:'x',protocol:'https:'},localStorage:{getItem:()=>null,setItem(){}},Intl,Date:D,console});
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);w.TicTime.set({zone:process.argv[3]});
console.log(JSON.stringify(process.argv.slice(4).map(t=>w.TicTime.format(t))));
"""


def fmt(now, zone, *t):
    r = subprocess.run(["node", "-e", JS, str(ROOT/"site_src"/"tic-time.js"), now, zone, *t], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


class Years(unittest.TestCase):
    def test_a_2026_time_says_its_year_in_2027(self):
        for zone in ("America/Chicago", "UTC"):
            self.assertIn("2026", fmt("2027-01-02T12:00:00Z", zone, "2026-10-31T20:27:00Z")[0])

    def test_a_time_in_the_current_year_does_not(self):
        self.assertNotIn("2027", fmt("2027-01-02T12:00:00Z", "UTC", "2027-01-01T20:27:00Z")[0])


if __name__ == "__main__":
    unittest.main()
