"""Common input checks for the analysis and plot sockets."""

import math


class OptionError(ValueError):
    """A validation message safe to return to the requesting client."""


def number(params, field, default):
    # React number inputs can send strings. Reject non-finite numbers and
    # booleans rather than treating a checkbox value as a measurement.
    value = params.get(field, default)
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        result = math.nan
    if isinstance(value, bool) or not math.isfinite(result):
        raise OptionError(f'Provide a finite number for {field}.')
    return result


def integer(params, field, default, minimum):
    value = number(params, field, default)
    if not value.is_integer() or value < minimum:
        raise OptionError(f'Set {field} to an integer of at least {minimum}.')
    return int(value)


def smoothing_widths(params, method):
    # Legacy lowess calls use fractions, not Savitzky-Golay windows. The
    # integer parser historically allowed only 1 and an optional final 0.
    if method == 'lowess':
        pre = integer(params, 'pre_smoothing', 21, 1)
        post = integer(params, 'post_smoothing', 21, 0)
        if pre != 1 or post > 1:
            raise OptionError('Use smoothing_type savgol for window widths.')
        return pre, post
    if method != 'savgol':
        raise OptionError('Set smoothing_type to savgol.')
    return (integer(params, 'pre_smoothing', 21, 3),
            integer(params, 'post_smoothing', 21, 0))


def validate_method(params, signals):
    kind = params['type']
    function = params.get('function')
    if kind in ('Induction Curve', 'Heatmap'):
        choices = ('Mean Expression', 'Max Expression', 'Alpha', 'Rho')
    elif kind == 'Kymograph':
        choices = ('Expression Rate (direct)', 'Expression Rate (indirect)')
    else:
        choices = ()
    if choices and function not in choices:
        raise OptionError(f'Choose a {kind} function from {", ".join(choices)}.')
    if not choices and function is not None:
        raise OptionError('Remove function for this analysis type.')

    def require_id(field):
        value = params.get(field)
        if type(value) is not int or value < 1:
            raise OptionError(f'Select a positive integer ID for {field}.')
        return value

    if kind == 'Heatmap':
        if require_id('analyte1') == require_id('analyte2'):
            raise OptionError('Choose two different chemicals for a heatmap.')
    elif kind in ('Kymograph', 'Induction Curve'):
        require_id('analyte')

    method = function or kind
    if method in ('Alpha', 'Rho', 'Expression Rate (direct)',
                  'Expression Rate (indirect)', 'Expression Rate (inverse)'):
        require_id('biomass_signal')
    if method == 'Rho':
        reference = require_id('ref_signal')
        if signals and reference not in signals:
            raise OptionError('Include ref_signal in signal or clear the signal filter.')
