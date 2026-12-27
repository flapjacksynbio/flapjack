from unittest.mock import AsyncMock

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
