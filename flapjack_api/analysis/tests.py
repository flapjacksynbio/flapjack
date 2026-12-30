from unittest.mock import AsyncMock, patch

import pandas as pd
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import TestCase

from registry.models import Assay, Measurement, Media, Sample, Signal, Study, Vector
from registry.util import get_measurements
from .analysis import Analysis
from .consumers import AnalysisConsumer


class BackgroundTests(TestCase):
    def test_matching_names_in_other_studies_do_not_affect_background(self):
        owner = User.objects.create(username='owner')
        signal = Signal.objects.create(owner=owner, name='OD')
        media = Media.objects.create(owner=owner, name='M')
        for name, value in [('Other', 50), ('Target', 2)]:
            study = Study.objects.create(owner=owner, name=name, public=False)
            assay = Assay.objects.create(study=study, name='A', temperature=37)
            blank = Sample.objects.create(assay=assay, media=media, row=1, col=1)
            Measurement.objects.create(sample=blank, signal=signal, time=0, value=value)

        sample = Sample.objects.create(assay=assay, media=media, row=1, col=2,
                                       vector=Vector.objects.create(owner=owner, name='V'))
        Measurement.objects.create(sample=sample, signal=signal, time=0, value=10)
        df = get_measurements([sample])
        analysis = Analysis({'type': 'Background Correct', 'biomass_signal': signal.pk},
                            [signal.pk])
        analysis.load_sample_context(df)
        result = analysis.analyze_data(df)
        self.assertEqual(result['Measurement'].tolist(), [8])

    @patch('analysis.consumers.fetch_measurements', new_callable=AsyncMock)
    def test_empty_analysis_finishes(self, fetch):
        fetch.return_value = pd.DataFrame()
        consumer = AnalysisConsumer({})
        consumer.user = None
        consumer.send = AsyncMock()
        async_to_sync(consumer.generate_data)({'params': {'analysis': {'type': 'Velocity'}}})
        consumer.send.assert_awaited_once_with(text_data='{"type": "finished"}')


class RatiometricTests(TestCase):
    @patch('analysis.analysis.curve_fit', return_value=([0.1, 1, 1, 0], None))
    @patch('analysis.analysis.get_biomass')
    def test_rho_keeps_a_row_per_signal(self, biomass, fit):
        biomass.return_value = pd.DataFrame({
            'Sample': 1, 'Time': [1, 2, 3], 'Measurement': [1., 2., 3.]})
        data = pd.DataFrame([
            dict(Sample=1, Signal_id=signal, Time=t, Measurement=slope * t)
            for signal, slope in [(2, 5), (3, 10)] for t in [1, 2, 3]
        ])
        analysis = Analysis({'type': 'Rho', 'biomass_signal': 1, 'ref_signal': 2}, [2, 3])
        with patch.object(analysis, 'bg_correct', side_effect=lambda frame: frame):
            result = analysis.ratiometric_rho(data)
        self.assertEqual(result.Signal_id.tolist(), [2, 3])
        self.assertAlmostEqual(result.Rho.iloc[0], 1)
        self.assertAlmostEqual(result.Rho.iloc[1], 2)
