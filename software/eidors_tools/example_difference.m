% EXAMPLE_DIFFERENCE  Time-difference image of a saline tank from two Impedance Test Panel exports.
%
%   1. Measure the tank with saline only           -> reference export (All Test folder)/eidors
%   2. Put the object in the tank, measure again   -> object export   (All Test folder)/eidors
%   3. Set the two paths below and run this script with EIDORS on the path:
%        run('C:\path\to\eidors\startup.m')
%
% Difference imaging is the right choice for our 2-terminal data: the electrode contact
% impedance is in every measurement, but it is (nearly) the same in both frames and cancels.
% Electrode 1..n of the tank must be in the same order and direction as in the EIDORS model
% (check with show_fem(imdl.fwd_model, [0 1]) - it numbers the electrodes).

here = fileparts(mfilename('fullpath'));
obj_folder = here;                                   % this run
ref_folder = fullfile(here, 'reference');            % its empty-tank reference (copied by the app)
if ~exist(fullfile(ref_folder, 'eidors_meas.csv'), 'file')
    error('No reference next to this run - set ref_folder to an empty-tank export.');
end

[stim, vh, info] = load_eidors(ref_folder);                       % middle frequency, |Z|
[stim2, vi]      = load_eidors(obj_folder, info.selected_frequency_Hz);
if ~isequal([stim.stim_pattern], [stim2.stim_pattern])
    error('The two exports used different electrode pairs.');
end

% 2D circular tank model with n electrodes (EIDORS common model)
imdl = mk_common_model('c2c2', info.n_elec);
imdl.fwd_model.stimulation = stim;
if isfield(imdl.fwd_model, 'meas_select')                          % the default select is for the
    imdl.fwd_model = rmfield(imdl.fwd_model, 'meas_select');       % adjacent pattern - not ours
end
imdl.reconst_type = 'difference';
imdl.hyperparameter.value = 0.03;                                  % regularisation: tune 0.01 ... 0.3

img = inv_solve(imdl, vh, vi);
figure; show_fem(img, [1 1]); axis equal; title(sprintf('Difference image @ %g Hz', info.selected_frequency_Hz));
