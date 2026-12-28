"""Analysis parameter and WebSocket regressions for the viewer and API clients."""

import json
from unittest.mock import AsyncMock, patch

import numpy as np
import pandas as pd
from asgiref.sync import async_to_sync
from django.test import SimpleTestCase
from scipy.signal import savgol_filter

from plot.consumers import PlotConsumer
from .analysis import Analysis
from .consumers import AnalysisConsumer


def series(n):
    return pd.DataFrame({
        'Sample': 1, 'Signal': 'GFP', 'Signal_id': 2, 'Time': np.arange(n),
        'Measurement': np.arange(n, dtype=float)**3,
    })


class SmoothingTests(SimpleTestCase):
    def test_bad_windows_identify_the_field_instead_of_truncating_or_crashing(self):
        for field, values in [('pre_smoothing', [0, 1, 2, 3.5, '3.5', False]),
                              ('post_smoothing', [-1, 3.5, '3.5', None])]:
            for value in values:
                with self.subTest(field=field, value=value):
                    params = dict(type='Velocity', pre_smoothing=3, post_smoothing=3)
                    params[field] = value
                    with self.assertRaisesRegex(ValueError, field):
                        Analysis(params, [2]).analyze_data(series(6))

    def test_defaults_even_rounding_and_optional_final_smoothing(self):
        # Even windows round up, including when that uses the whole input.
        for params, n, pre, post in [
            ({}, 22, 21, 21),
            (dict(pre_smoothing='4', post_smoothing=4), 5, 5, 5),
            *[(dict(pre_smoothing=3, post_smoothing=w), 6, 3, None) for w in (0, 1, 2)],
        ]:
            with self.subTest(params=params):
                data = series(n)
                result = Analysis(dict(type='Velocity', **params), [2]).analyze_data(data)
                expected = savgol_filter(data.Measurement, pre, 2, deriv=1)
                if post:
                    expected = savgol_filter(expected, post, 2)
                np.testing.assert_allclose(result.Velocity, expected)

    def test_legacy_lowess_integer_fractions_still_run(self):
        for post in (0, 1):
            with self.subTest(post=post):
                params = dict(type='Velocity', smoothing_type='lowess',
                              pre_smoothing=1, post_smoothing=post)
                velocity = Analysis(params, [2]).analyze_data(series(6)).Velocity
                self.assertEqual(len(velocity), 6)
                self.assertTrue(np.isfinite(velocity).all())

    def test_short_series_give_no_rows_including_velocity_summaries(self):
        for kind in ('Velocity', 'Mean Velocity', 'Max Velocity'):
            with self.subTest(kind=kind):
                analysis = Analysis(dict(type=kind), [2])
                self.assertTrue(analysis.analyze_data(series(21)).empty)
                self.assertFalse(analysis.analyze_data(series(22)).empty)

    @patch.object(Analysis, 'bg_correct', lambda self, frame: frame)
    @patch('analysis.analysis.get_biomass')
    def test_check_effective_windows_after_indirect_time_alignment(self, biomass):
        # Alignment excludes the right endpoint, leaving n - 1 points.
        for kind in ('Expression Rate (indirect)', 'Kymograph'):
            params = dict(type=kind, biomass_signal=1, pre_smoothing=4, post_smoothing=4)
            if kind == 'Kymograph':
                params.update(analyte=7, function='Expression Rate (indirect)')
            for n in (5, 6):
                with self.subTest(kind=kind, n=n):
                    data = series(n).assign(Concentration1=1., Chemical_id=[[7]]*n)
                    biomass.return_value = series(n).assign(Measurement=2.)
                    result = Analysis(params, [2]).analyze_data(data)
                    self.assertEqual(len(result), 0 if n == 5 else 5)


class RequestTests(SimpleTestCase):
    def frames(self, route, analysis, data, **options):
        consumer = (PlotConsumer if route == 'plot' else AnalysisConsumer)({})
        consumer.user = None
        consumer.send = AsyncMock()
        params = dict(sample=[1, 2], signal=[2], analysis=analysis)
        if route == 'plot':
            params['plotOptions'] = dict(subplots='Signal', markers='Vector',
                                         normalize='None', plot='Mean +/- std')
            params['plotOptions'].update(options)
        with patch(route + '.consumers.fetch_measurements', new_callable=AsyncMock,
                   return_value=data):
            async_to_sync(consumer.receive)(json.dumps(dict(type=route, parameters=params)))
        return [json.loads(call.kwargs['text_data']) for call in consumer.send.await_args_list]

    def request(self, route, analysis, **options):
        reply, = self.frames(route, analysis, pd.DataFrame(), **options)
        return reply

    def test_short_sample_does_not_discard_the_next_result(self):
        data = pd.concat([series(21), series(22).assign(Sample=2)], ignore_index=True)
        data['Vector'] = 'V'
        params = dict(type='Mean Velocity')
        short, valid, done = self.frames('analysis', params, data)
        self.assertEqual(json.loads(short['data']), {})
        table = json.loads(valid['data'])
        self.assertEqual(list(table['Sample'].values()), [2])
        self.assertEqual(done, {'type': 'finished'})

        frames = self.frames('plot', params, data)
        self.assertEqual(frames[-1]['type'], 'plot_data')
        bar, = json.loads(frames[-1]['data']['figure'])['data']
        self.assertAlmostEqual(bar['y'][0], next(iter(table['Velocity'].values())))

    def test_omitted_or_empty_signals_include_the_reference(self):
        for signals in (None, [], [2, 3]):
            with self.subTest(signals=signals):
                params = dict(type='Rho', biomass_signal=1, ref_signal=2)
                self.assertEqual(Analysis(params, signals).ref_name, 2)

    def test_invalid_requests_return_one_actionable_error_even_on_empty_queries(self):
        cases = [
            (dict(type='Velocity', smoothing_type='unsupported'), 'smoothing_type'),
            (dict(type='Velocity', smoothing_type='lowess'), 'smoothing_type'),
            (dict(type='Expression Rate (direct)', biomass_signal=1, degr='x'), 'degr'),
            (dict(type='Velocity', pre_smoothing=0), 'pre_smoothing'),
            (dict(type='Mean Velocity', pre_smoothing=1), 'pre_smoothing'),
            (dict(type='Max Velocity', pre_smoothing=2), 'pre_smoothing'),
            (dict(type='Expression Rate (indirect)', biomass_signal=1,
                  post_smoothing=3.5), 'post_smoothing'),
            (dict(type='Kymograph', function='Expression Rate (indirect)',
                  analyte=7, biomass_signal=1, pre_smoothing='3.5'), 'pre_smoothing'),
            (dict(type='Expression Rate (inverse)', biomass_signal=1, n_gaussians=0),
             'n_gaussians'),
            (dict(type='Expression Rate (inverse)', biomass_signal=1, n_gaussians=2.5),
             'n_gaussians'),
            (dict(type='Kymograph', function='Mean Expression', analyte=7), 'function'),
            (dict(type='Induction Curve', analyte=7), 'function'),
            (dict(type='Heatmap', function='Max Expression', analyte1=7, analyte2=7),
             'different'),
            (dict(type='Induction Curve', analyte=7, function='Alpha'), 'biomass_signal'),
            (dict(type='Rho', biomass_signal=1, ref_signal=3), 'ref_signal'),
        ]
        for route in ('analysis', 'plot'):
            for params, field in cases:
                with self.subTest(route=route, params=params):
                    reply = self.request(route, params)
                    self.assertEqual(reply['type'], 'error')
                    self.assertIn(field, reply['data'])

    def test_invalid_plot_options(self):
        for options in [dict(normalize='Min/Max'), dict(markers='unknown'),
                        dict(subplots='unknown'), dict(plot='unknown')]:
            with self.subTest(options=options):
                reply = self.request('plot', dict(type='Mean Expression'), **options)
                self.assertEqual(reply['type'], 'error')
                self.assertIn(next(iter(options)), reply['data'])

    def test_valid_optional_fields_and_nested_analyses_still_allow_empty_results(self):
        for route in ('analysis', 'plot'):
            for params in [dict(type='Mean Expression'), dict(type='Max Expression'),
                           dict(type='Heatmap', analyte1=7, analyte2=8, function='Rho',
                                biomass_signal=1, ref_signal=2),
                           dict(type='Induction Curve', analyte=7, function='Mean Expression'),
                           dict(type='Kymograph', analyte=7, function='Expression Rate (direct)',
                                biomass_signal=1)]:
                with self.subTest(route=route, params=params):
                    reply = self.request(route, params)
                    expected = 'finished' if route == 'analysis' else 'plot_data'
                    self.assertEqual(reply['type'], expected)
