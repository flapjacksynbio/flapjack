# Built in imports.
import json
import asyncio
from collections import defaultdict
# Third Party imports.
from channels.db import database_sync_to_async
from channels.exceptions import DenyConnection
from channels.generic.websocket import AsyncWebsocketConsumer
from . import plotting
from analysis.analysis import Analysis
from analysis.options import OptionError
from analysis.util import *
from registry.util import get_samples, get_measurements
from registry.models import Signal, Chemical
from plotly.subplots import make_subplots
import plotly
import pandas as pd
import time
import math

# 'Vector' and 'Strain' are kept as aliases so pyFlapjack keeps working.
group_fields = {
    'Vector': 'Vector',
    'Plasmid': 'Vector',
    'Strain': 'Strain',
    'Chassis': 'Strain',
    'Study': 'Study',
    'Signal': 'Signal',
    'Assay': 'Assay',
    'Media': 'Media',
    'Supplement': 'Supplement',
}


def validate_plot_options(options, analysis):
    if not isinstance(options, dict):
        raise OptionError('Provide plotOptions for this plot.')
    for field in ('subplots', 'markers'):
        if options.get(field) not in tuple(group_fields):
            raise OptionError(f'Choose {field} from {", ".join(group_fields)}.')
    if options.get('plot') not in ('Mean', 'Mean +/- std', 'All data points'):
        raise OptionError('Set plot to Mean, Mean +/- std or All data points.')
    normalize = options.get('normalize')
    if normalize not in ('None', 'Temporal Mean', 'Min/Max', 'Mean/std'):
        raise OptionError('Set normalize to None, Temporal Mean, Min/Max or Mean/std.')
    if analysis:
        properties = plotting.plot_properties.get(analysis.analysis_type)
        if not properties:
            raise OptionError('Use the analysis socket for Background Correct.')
        if properties['plot_type'] in ('bar', 'heatmap', 'induction') and normalize != 'None':
            raise OptionError('Set normalize to None for a summary analysis.')


def _label_chassis(df, samples):
    """Keep distinct strain memberships separate in the plot's Strain column."""
    names = (df.drop_duplicates('Sample').set_index('Sample')['Strain']
             .fillna('(missing)').to_dict())
    # get_measurements prefetched these relations. Consider only samples
    # with a measurement for the requested signals, including whole consortia.
    memberships = {
        sample.pk: tuple(sorted(strain.pk for strain in sample.strain.all()))
        for sample in samples if sample.pk in names
    }
    identities = defaultdict(set)
    for sample_id, ids in memberships.items():
        identities[names[sample_id]].add(ids)
    for sample_id, ids in memberships.items():
        name = names[sample_id]
        if ids and len(identities[name]) > 1:
            prefix = '+'.join(f'#{pk}' for pk in ids)
            label = f'{prefix} {name}'
            # A user-entered name may itself look like a qualified label.
            while label in identities:
                label = '#' + label
            names[sample_id] = label
    df['Strain'] = df['Sample'].map(names)


@database_sync_to_async
def fetch_measurements(params, signals, user):
    """Resolve the sample query and load its measurements.

    Runs in a worker thread so the sync ORM is not called from the event loop.
    Scoped to studies the user may read. Returns None when nothing matches.
    """
    s = get_samples(params, user)
    if not s:
        return None
    df = get_measurements(s, signals)
    options = params['plotOptions']
    if not df.empty and any(group_fields[options[key]] == 'Strain'
                            for key in ('subplots', 'markers')):
        _label_chassis(df, s)
    return df


@database_sync_to_async
def get_chemical_name(chemical_id):
    return Chemical.objects.get(id=chemical_id).name


@database_sync_to_async
def analyze_sample(analysis, group):
    """Analysis reaches the database for biomass and background, so it cannot
    run on the event loop."""
    return analysis.analyze_data(group)


class PlotConsumer(AsyncWebsocketConsumer):
    """Collect sample results into a single Plotly figure for the viewer."""

    async def connect(self):
        self.user = self.scope["user"]
        await self.accept()
        await self.channel_layer.group_add(
            "asd",
            self.channel_name
        )

    async def plot(self, df, 
                    mean=False, 
                    std=False, 
                    normalize=False, 
                    groupby1=None, 
                    groupby2=None,
                    font_size=10,
                    xlabel='Time',
                    ylabel='Measurement',
                    xcolumn='Time',
                    ycolumn='Measurement',
                    plot_type='timeseries'):
        '''
            Generate plot data for frontend plotly plot generation
        '''
        n_measurements = len(df)
        if n_measurements == 0:
            return None

        colors = {}
        colidx = 0
        subplot_index = 0
        try:
            groupby1 = group_fields[groupby1]
            groupby2 = group_fields[groupby2]
        except KeyError as e:
            raise ValueError(
                f'Unknown group-by field {e.args[0]!r}. '
                f'Valid values: {", ".join(sorted(group_fields))}.'
            )
        # pandas groupby otherwise drops wells with missing metadata.
        df = df.fillna({groupby1: "(missing)", groupby2: "(missing)"})
        grouped = df.groupby(groupby1)
        # A mean curve interpolates each sample separately. Keep distinct
        # signals out of the same interpolation even when grouped by metadata.
        split_signals = (plot_type == 'timeseries' and mean
                         and 'Signal' not in (groupby1, groupby2)
                         and df['Signal_id'].nunique() > 1)
        marker_fields = [groupby2, 'Signal_id'] if split_signals else groupby2
        ncolors = len(plotting.palette)
        progress = 0

        # Compute number of rows and columns
        n_sub_plots = len(grouped)
        rows,cols = plotting.optimal_grid(n_sub_plots)
        
        # Construct subplots
        start = time.time()
        fig = make_subplots(
                            rows=rows, cols=cols,
                            subplot_titles=[name for name,g in grouped],
                            shared_xaxes=True, shared_yaxes=False,
                            vertical_spacing=0.1, horizontal_spacing=0.1
                            ) 
        end = time.time()

        # Add traces to subplots
        print('make_subplots took %g'%(end-start), flush=True)
        for name1,g1 in grouped:
            for name2, g2 in g1.groupby(marker_fields):
                if split_signals:
                    name2 = f"{name2[0]} / {g2['Signal'].iloc[0]} ({name2[1]})"
                # Choose color and whether to show in legend
                if name2 not in colors:
                    colors[name2] = plotting.palette[colidx%ncolors]
                    colidx += 1
                    show_legend_group = True
                else:
                    show_legend_group = False

                # Which position the subplot is in
                row = 1 + subplot_index//cols
                col = 1 + subplot_index%cols
            
                # Decide color for line, use signal color if appropriate
                color = colors[name2]
                if groupby2=='Signal':
                    color_string = g2['Color'].values[0]
                    try:
                        color_int = int(color_string[1:], 16)
                        color = color_string
                    except:
                        if color_string in plotting.plotly_colors:
                            color = color_string

                # Add traces to figure
                if plot_type == 'timeseries':
                    fig = plotting.make_timeseries_traces(
                            fig,
                            g2,
                            color=color, 
                            mean=mean, 
                            std=std, 
                            normalize=normalize,
                            show_legend_group=show_legend_group,
                            group_name=str(name2),
                            row=row, col=col,
                            ycolumn=ycolumn
                        )
                elif plot_type == 'bar':
                    fig = plotting.make_bar_traces(
                            fig,
                            g2,
                            color=color, 
                            mean=mean, 
                            std=std, 
                            normalize=normalize,
                            show_legend_group=show_legend_group,
                            group_name=str(name2),
                            row=row, col=col,
                            xcolumn=groupby2,
                            ycolumn=ycolumn
                        )
                elif plot_type == 'induction':
                    fig = plotting.make_induction_traces(
                            fig,
                            g2,
                            color=color, 
                            mean=mean, 
                            std=std, 
                            normalize=normalize,
                            show_legend_group=show_legend_group,
                            group_name=str(name2),
                            row=row, col=col,
                            ycolumn=ycolumn
                        )
                elif plot_type == 'heatmap':
                    fig = plotting.make_heatmap_traces(
                            fig,
                            g2, 
                            mean=mean, 
                            std=std, 
                            normalize=normalize,
                            show_legend_group=show_legend_group,
                            group_name=str(name2),
                            row=row, col=col,
                            ycolumn=ycolumn
                        )
                elif plot_type == 'kymograph':
                    fig = plotting.make_kymograph_traces(
                            fig,
                            g2, 
                            mean=mean, 
                            std=std, 
                            normalize=normalize,
                            show_legend_group=show_legend_group,
                            group_name=str(name2),
                            row=row, col=col,
                            ycolumn=ycolumn
                        )
                else:
                    print('Unsupported plot type, ', plot_type, flush=True)
                
                # Format axes
                plotting.format_axes(fig, 
                                        row, col, rows, 
                                        xlabel=xlabel, 
                                        ylabel=ylabel, 
                                        font_size=font_size)

                # Update progress bar
                progress += len(g2)
                await self.send(text_data=json.dumps({
                    'type': 'progress_update',
                    'data': {'progress': int(50 + 50 * progress / n_measurements)}
                }))
                await asyncio.sleep(0)
            # Next subplot
            subplot_index += 1
        if plot_type=='kymograph' or plot_type=='induction':
            xaxis_type, yaxis_type = 'log', None
        elif plot_type=='heatmap':
            xaxis_type, yaxis_type = 'log', 'log'
        else:
            xaxis_type, yaxis_type = None, None
        plotting.layout_screen(fig, xaxis_type=xaxis_type, yaxis_type=yaxis_type, font_size=font_size)
        return fig

    async def run_analysis(self, df, analysis):
        """Reserve the first half of progress for analysis and the rest for plotting."""
        if len(df)==0:
            return df
        await database_sync_to_async(analysis.load_sample_context)(df)
        grouped = df.groupby('Sample')
        result_dfs = []
        n_samples = len(grouped)
        progress = 0
        for id,g in grouped:
            result_df = await analyze_sample(analysis, g)
            result_dfs.append(result_df)
            progress += 1
            await self.send(text_data=json.dumps({
                'type': 'progress_update',
                'data': {'progress': int(50 * progress / n_samples)}
            }))
            await asyncio.sleep(0)
        df = pd.concat(result_dfs)
        return df

    async def generate_data(self, event):
        params = event['params']
        plot_options = params.get('plotOptions')
        signals = params.get('signal')
        analysis_params = params.get('analysis')
        try:
            analysis = Analysis(analysis_params, signals) if analysis_params else None
            validate_plot_options(plot_options, analysis)
        except OptionError as error:
            await self.send(text_data=json.dumps({'type': 'error', 'data': str(error)}))
            return
        df = await fetch_measurements(params, signals, self.user)
        if df is not None and not df.empty:
            # Default axis labels for raw measurements
            xlabel, ylabel = 'Time (h)', 'Measurement (AU)'
            xcolumn, ycolumn = 'Time', 'Measurement'

            # Default plot type for raw measurements
            plot_type = 'timeseries'

            # Run analysis if selected
            if analysis:
                # What analysis to run
                analysis_type = analysis.analysis_type

                # Set up the properties of the plot
                xlabel, ylabel = plotting.plot_properties[analysis_type]['axis_labels']
                plot_type = plotting.plot_properties[analysis_type]['plot_type']
                
                # Is this a kymograph or induction curve or other nested analysis?
                analysis_function = analysis.function
                if analysis_function:
                    # If so, use the data column for that analysis
                    ycolumn = plotting.plot_properties[analysis_function]['data_column']
                    # Analysis does not specify ylabel, use that from analysis function
                    if not ylabel:
                        _,ylabel = plotting.plot_properties[analysis_function]['axis_labels']
                else:
                    # Otherwise use the top level analysis type's data column
                    ycolumn = plotting.plot_properties[analysis_type]['data_column']

                # Analyze the data
                df = await self.run_analysis(df, analysis)

            # Normalize the data if required
            normalize = plot_options['normalize']
            if not df.empty and normalize and normalize!='None':
                print('normalizing', flush=True)
                print('normalize', normalize, flush=True)
                df = normalize_data(df, normalize, ycolumn)

            # Correct axis labels for heatmap and kymograph
            if not df.empty and plot_type == 'heatmap':
                xlabel = 'Concentration ' + await get_chemical_name(analysis.chemical_id1) + ' (M)'
                ylabel = 'Concentration ' + await get_chemical_name(analysis.chemical_id2) + ' (M)'
            elif not df.empty and plot_type == 'kymograph':
                xlabel = 'Concentration ' + await get_chemical_name(analysis.chemical_id) + ' (M)'
            elif not df.empty and plot_type == 'induction':
                xlabel = 'Concentration ' + await get_chemical_name(analysis.chemical_id) + ' (M)'

            # Plot figure
            subplots = plot_options['subplots']
            markers = plot_options['markers']
            normalize = plot_options['normalize']
            mean = 'Mean' in plot_options['plot']
            std = 'std' in plot_options['plot']
            fig = await self.plot(df, 
                                groupby1=subplots, 
                                groupby2=markers,
                                mean=mean, std=std,
                                xlabel=xlabel, ylabel=ylabel,
                                xcolumn=xcolumn, ycolumn=ycolumn,
                                plot_type=plot_type,
                                normalize=normalize
                                )
            if fig:
                fig_json = fig.to_json()
            else:
                fig_json = ''
        else:
            print('No samples found for query params', flush=True)
            fig_json = ''
        # The client parses the envelope first and the figure string second.
        # An empty string tells the viewer to display its no-data state.
        await self.send(text_data=json.dumps({
            'type': 'plot_data',
            'data': {
                'figure': fig_json
            }
        }))
        
    async def receive(self, text_data):
        data = json.loads(text_data)
        if data['type'] == 'plot':
            await self.generate_data({'params': data['parameters']})

    async def disconnect(self, message):
        await self.channel_layer.group_discard(
            "asd",
            self.channel_name
        )
