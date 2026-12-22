# Modified timing libraries

These three files are copies of the IHP `sg13cmos5l_stdcell` liberty files, from
PDK version `e73adb4045731ddec21634146d536380057f6a26`. They are licensed under the
Apache License 2.0, and each file keeps its original copyright header.

One line differs in each file: `default_max_fanout` is 32 instead of 8.
No timing, capacitance, slew or power value is changed.

OpenROAD applies the tightest fanout limit it finds, so the library value of 8
overrides `MAX_FANOUT_CONSTRAINT` in `src/config.json`. That limit made the flow add
thousands of buffers that the slew and capacitance limits do not require, and
they sit on the slowest paths. Those two limits still bound the load of every net.

`sw/tests/test_timing_libs.py` restores the original line and compares the SHA-256
of each file with the hash of the PDK original.
