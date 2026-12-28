import json
import math
from unittest.mock import AsyncMock

import numpy as np
import pandas as pd
from asgiref.sync import async_to_sync
from django.test import SimpleTestCase

from .consumers import PlotConsumer


class PlotTests(SimpleTestCase):
    def test_mean_curves_keep_signals_separate_with_missing_metadata(self):
        data = pd.DataFrame([
            dict(Sample=1, Media=None, Vector='V', Signal_id=i, Signal=name,
                 Time=t, Measurement=value)
            for i, name, value in [(1, 'GFP', 10), (2, 'RFP', 100)]
            for t in range(5)
        ])
        consumer = PlotConsumer({})
        consumer.send = AsyncMock()
        fig = async_to_sync(consumer.plot)(
            data, mean=True, groupby1='Media', groupby2='Vector')
        self.assertEqual(len(fig.data), 2)
        for trace, name, value in zip(fig.data, ['GFP', 'RFP'], [10, 100]):
            self.assertIn(name, trace.name)
            self.assertAlmostEqual(trace.y[0], value)

    def test_all_curves_and_bands_are_separate_under_metadata_groupings(self):
        data = pd.DataFrame([
            dict(Sample=sample, Study='S', Assay='A', Strain='C', Vector='V',
                 Signal_id=signal, Signal='same', Time=t, Measurement=base + delta)
            for signal, base in [(1, 10), (2, 100)]
            for sample, delta in [(1, -2), (2, 2)]
            for t in range(5)
        ])
        for panel, marker in [('Study', 'Plasmid'), ('Assay', 'Chassis')]:
            with self.subTest(panel=panel, marker=marker):
                consumer = PlotConsumer({})
                consumer.send = AsyncMock()
                fig = async_to_sync(consumer.plot)(
                    data, mean=True, std=True, groupby1=panel, groupby2=marker)
                self.assertEqual(len(fig.data), 4)
                for i, base in [(0, 10), (2, 100)]:
                    curve, band = fig.data[i:i+2]
                    np.testing.assert_allclose(curve.y, np.full(40, base))
                    np.testing.assert_allclose(band.y, [base + 2]*40 + [base - 2]*40)

    def test_bars_export_group_mean_and_sample_std_for_all_legacy_flags(self):
        data = pd.DataFrame({
            'Sample': [1, 2], 'Study': 'S', 'Vector': 'V', 'Expression': [10., 100.]})
        for mean, std in [(True, True), (True, False), (False, False)]:
            with self.subTest(mean=mean, std=std):
                consumer = PlotConsumer({})
                consumer.send = AsyncMock()
                fig = async_to_sync(consumer.plot)(
                    data, groupby1='Study', groupby2='Plasmid', plot_type='bar',
                    ycolumn='Expression', mean=mean, std=std)
                bar, = json.loads(fig.to_json())['data']
                self.assertEqual(bar['y'], [55])
                self.assertTrue(bar['error_y']['visible'])
                self.assertAlmostEqual(bar['error_y']['array'][0], 45 * math.sqrt(2))
