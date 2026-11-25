EIDORS export - Impedance Test Panel
====================================

Every All Test run writes an "eidors" folder next to data.csv:

  eidors_meas.csv     one row per electrode pair, frequency and frame
  eidors_info.json    electrode count, frequencies, how the patterns are built
  load_eidors.m       MATLAB/Octave: builds fwd_model.stimulation and the EIDORS data object
  example_difference.m   reference (saline only) vs object -> difference image

Quick start (MATLAB or Octave with EIDORS, https://eidors3d.sourceforge.net):

  run('C:\path\to\eidors\startup.m')
  [stim, data, info] = load_eidors('C:\...\alltest\<run>\eidors');
  fmdl.stimulation = stim;          % your forward model
  % data.meas(k) is the measurement for stim(k)

Measurement model
  Our hardware measures 2-terminal impedances: current in and voltage out on the same pair (i, j).
  stim_pattern = +1 A at i, -1 A at j; meas_pattern = +1 at i, -1 at j; value = Z_ij (volts at 1 A).
  Z(i->j) and Z(j->i) are averaged; n electrodes -> n(n-1)/2 measurements (16 -> 120).
  Use difference imaging (two frames): contact impedance cancels.
