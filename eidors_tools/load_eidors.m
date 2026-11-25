function [stim, data, info] = load_eidors(folder, freq_hz, quantity, frames)
% LOAD_EIDORS  Load an Impedance Test Panel export (folder "eidors") for EIDORS.
%
%   [stim, data, info] = load_eidors(folder)
%   [stim, data, info] = load_eidors(folder, freq_hz)            nearest measured frequency
%   [stim, data, info] = load_eidors(folder, [], quantity)       'abs' (default) | 'real' | 'imag' | 'complex'
%   [stim, data, info] = load_eidors(folder, [], [], frames)     frame numbers (default: all)
%
%   stim : fwd_model.stimulation structure array, one 2-terminal pattern per electrode pair
%          stim(k).stimulation  = 'Amps'
%          stim(k).stim_pattern = n_elec x 1, +I at inj_plus, -I at inj_minus
%          stim(k).meas_pattern = 1 x n_elec, +1 at meas_plus, -1 at meas_minus
%   data : EIDORS data struct; data.meas is n_meas x n_frames, row k belongs to stim(k)
%   info : contents of eidors_info.json plus the selected frequency
%
%   Use:  fmdl.stimulation = stim;   then fwd_solve / inv_solve as usual (see example_difference.m).
%   Works in MATLAB (R2017b+) and Octave (8.4+).

if nargin < 2, freq_hz = []; end
if nargin < 3 || isempty(quantity), quantity = 'abs'; end
if nargin < 4, frames = []; end

info = jsondecode(fileread(fullfile(folder, 'eidors_info.json')));
M = dlmread(fullfile(folder, 'eidors_meas.csv'), ',', 1, 0);
% columns: 1 frame, 2 meas_index, 3 inj_plus, 4 inj_minus, 5 meas_plus, 6 meas_minus,
%          7 frequency_Hz, 8 Z_real, 9 Z_imag, 10 Z_abs, 11 n_directions, 12 recip_diff
f_all = unique(M(:, 7));
if isempty(freq_hz)
    fsel = f_all(ceil(numel(f_all) / 2));                 % middle frequency
else
    [~, k] = min(abs(f_all - freq_hz));
    fsel = f_all(k);
end
if isempty(frames)
    frames = unique(M(:, 1))';
end

n = info.n_elec;
I = info.current_A;
rows1 = M(:, 7) == fsel & M(:, 1) == frames(1);
P = M(rows1, :);
[~, order] = sort(P(:, 2));
P = P(order, :);
nm = size(P, 1);

stim = struct('stimulation', {}, 'stim_pattern', {}, 'meas_pattern', {});
for k = 1:nm
    s = zeros(n, 1);  s(P(k, 3)) = I;  s(P(k, 4)) = -I;
    m = zeros(1, n);  m(P(k, 5)) = 1;  m(P(k, 6)) = -1;
    stim(k).stimulation = 'Amps';
    stim(k).stim_pattern = s;
    stim(k).meas_pattern = m;
end

meas = zeros(nm, numel(frames));
for c = 1:numel(frames)
    R = M(M(:, 7) == fsel & M(:, 1) == frames(c), :);
    [~, o] = sort(R(:, 2));
    R = R(o, :);
    if size(R, 1) ~= nm || any(any(R(:, 3:6) ~= P(:, 3:6)))
        error('load_eidors: frame %d has different electrode pairs than frame %d', frames(c), frames(1));
    end
    z = complex(R(:, 8), R(:, 9));
    switch lower(quantity)
        case 'abs',     v = abs(z);
        case 'real',    v = real(z);
        case 'imag',    v = imag(z);
        case 'complex', v = z;
        otherwise, error('load_eidors: quantity must be abs, real, imag or complex');
    end
    meas(:, c) = v * I;                                   % voltage for current I
end

data = struct('type', 'data', 'name', sprintf('%s @ %g Hz (%s)', folder, fsel, quantity), 'meas', meas);
info.selected_frequency_Hz = fsel;
info.quantity = quantity;
info.frames = frames;
end
