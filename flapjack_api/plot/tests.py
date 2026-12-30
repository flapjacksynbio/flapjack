import json
import math
from unittest.mock import AsyncMock

import numpy as np
import pandas as pd
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TransactionTestCase

from registry.models import Assay, Measurement, Sample, Signal, Strain, Study
from registry.util import get_measurements

from .consumers import PlotConsumer


class ChassisPlotTests(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='owner')
        self.study = Study.objects.create(owner=self.user, name='Study', public=False)
        self.assay = Assay.objects.create(study=self.study, name='Assay', temperature=37)
        self.signal = Signal.objects.create(owner=self.user, name='Reporter')
        self.first = Strain.objects.create(owner=self.user, name='Host')
        self.second = Strain.objects.create(owner=self.user, name='Host')

    def sample(self, col, value, *strains):
        sample = Sample.objects.create(assay=self.assay, row=1, col=col)
        sample.strain.add(*strains)
        Measurement.objects.bulk_create([
            Measurement(sample=sample, signal=self.signal, time=t, value=value)
            for t in range(5)
        ])
        return sample

    def figure(self, panel, marker, **filters):
        consumer = PlotConsumer({})
        consumer.user = self.user
        consumer.send = AsyncMock()
        options = dict(subplots=panel, markers=marker, plot='Mean', normalize='None')
        params = dict(study=[self.study.pk], plotOptions=options, **filters)
        async_to_sync(consumer.receive)(json.dumps(dict(type='plot', parameters=params)))
        message = json.loads(consumer.send.call_args.kwargs['text_data'])
        self.assertEqual(message['type'], 'plot_data')
        return json.loads(message['data']['figure'])

    def test_same_name_means_follow_identity_in_panels_and_markers(self):
        low = self.sample(1, 10, self.first)
        high = self.sample(2, 100, self.second)
        for first, second in [(self.first, self.second), (self.second, self.first)]:
            low.strain.set([first])
            high.strain.set([second])
            expected = {f'#{first.pk} Host': 10, f'#{second.pk} Host': 100}
            for panel, marker in [('Study', 'Chassis'), ('Strain', 'Study'),
                                  ('Study', 'Strain'), ('Chassis', 'Study')]:
                with self.subTest(panel=panel, marker=marker, low=first.pk):
                    fig = self.figure(panel, marker)
                    traces = fig['data']
                    labels = ([t['name'] for t in traces] if panel == 'Study' else
                              [a['text'] for a in fig['layout']['annotations']])
                    self.assertCountEqual([round(t['y'][0]) for t in traces], [10, 100])
                    self.assertCountEqual(labels, expected)
                    for label, trace in zip(labels, traces):
                        np.testing.assert_allclose(trace['y'], [expected[label]] * 40)

    def test_consortia_group_by_complete_membership_without_duplicating_points(self):
        partner = Strain.objects.create(owner=self.user, name='Partner')
        self.sample(1, 8, self.first, partner)
        self.sample(2, 12, partner, self.first)
        self.sample(3, 100, self.second, partner)
        frame = get_measurements(Sample.objects.filter(assay=self.assay))
        self.assertEqual(len(frame), 15)
        self.assertEqual(set(frame['Strain']), {'Host+Partner'})
        self.assertEqual([c for c in frame if 'strain' in c.lower()], ['Strain'])
        fig = self.figure('Study', 'Chassis')
        expected = {f'#{self.first.pk}+#{partner.pk} Host+Partner': 10,
                    f'#{self.second.pk}+#{partner.pk} Host+Partner': 100}
        self.assertCountEqual([t['name'] for t in fig['data']], expected)
        for trace in fig['data']:
            np.testing.assert_allclose(trace['y'], [expected[trace['name']]] * 40)

    def test_unambiguous_names_and_unrelated_grouping_are_unchanged(self):
        self.sample(1, 10, self.first)
        self.sample(2, 100, self.second)
        one, = self.figure('Study', 'Chassis', strain=[self.first.pk])['data']
        self.assertEqual(one['name'], 'Host')
        np.testing.assert_allclose(one['y'], [10] * 40)
        group, = self.figure('Study', 'Assay')['data']
        self.assertEqual(group['name'], 'Assay')
        np.testing.assert_allclose(group['y'], [55] * 40)

    def test_literal_names_cannot_collide_with_generated_or_missing_labels(self):
        qualified = Strain.objects.create(owner=self.user, name=f'#{self.first.pk} Host')
        missing = Strain.objects.create(owner=self.user, name='(missing)')
        self.sample(1, 10, self.first)
        self.sample(2, 20, self.second)
        self.sample(3, 30, qualified)
        self.sample(4, 40, missing)
        self.sample(5, 50)
        traces = self.figure('Study', 'Chassis')['data']
        self.assertEqual(len({t['name'] for t in traces}), 5)
        self.assertCountEqual([round(t['y'][0]) for t in traces], [10, 20, 30, 40, 50])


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
