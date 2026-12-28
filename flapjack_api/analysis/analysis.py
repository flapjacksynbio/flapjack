import numpy as np
import pandas as pd
from scipy.optimize import curve_fit
from django_pandas.io import read_frame
from registry.models import *
from registry.util import *
from analysis.util import *
from . import inverse
from .options import OptionError, integer, number, smoothing_widths, validate_method
from scipy.interpolate import interp1d, UnivariateSpline
from scipy.signal import medfilt, savgol_filter
# Only the lowess smoother, not statsmodels.api: the full API imports
# statsmodels.tsa, which needs scipy.linalg.pinv2, removed in newer scipy. The
# broad import raises ImportError and takes the whole analysis module with it.
from statsmodels.nonparametric.smoothers_lowess import lowess as _lowess
import wellfare as wf
import time


def savgol_window(value, polyorder=2):
    """Coerce a user-supplied smoothing width into a window scipy accepts.

    savgol_filter requires an odd window strictly greater than the polynomial
    order. Zero and even values reached it unguarded and failed inside scipy
    with a message naming neither the parameter nor the value that was set.
    Returns None when no smoothing should be applied.
    """
    try:
        window = int(value)
    except (TypeError, ValueError):
        return None
    if window <= polyorder:
        return None
    if window % 2 == 0:
        window += 1
    return window


remove_background = {
        'Velocity': False,
        'Mean Velocity': False,
        'Max Velocity': False,
        'Expression Rate (indirect)': True,
        'Expression Rate (direct)': True,
        'Expression Rate (inverse)': True,
        'Mean Expression': True,
        'Max Expression': True,
        'Induction Curve': True,
        'Heatmap': True,
        'Kymograph': True,
        'Alpha': True,
        'Rho': True,
        'Background Correct': True
    }

class Analysis:
    """Run one request's analysis across samples, sharing its control cache.

    Both WebSocket consumers call analyze_data once per sample. Keep IDs for
    database lookups and use the display columns only for grouping and labels.
    """

    def __init__(self, params, signals):
        if (not isinstance(params, dict) or not isinstance(params.get('type'), str)
                or params['type'] not in remove_background):
            raise OptionError('Choose a supported analysis type.')
        validate_method(params, signals)
        self.set_params(params)
        self.signals = signals
        # Functions to call for particular analysis types
        self.analysis_funcs = {
            'Velocity': self.velocity,
            'Expression Rate (indirect)': self.expression_rate_indirect,
            'Expression Rate (direct)': self.expression_rate_direct,
            'Expression Rate (inverse)': self.expression_rate_inverse,
            'Mean Velocity': self.mean_velocity,
            'Max Velocity': self.max_velocity,
            'Mean Expression': self.mean_expression,
            'Max Expression': self.max_expression,
            'Induction Curve': self.induction_curve,
            'Heatmap': self.heatmap,
            'Kymograph': self.kymograph,
            'Alpha': self.ratiometric_alpha,
            'Rho': self.ratiometric_rho,
            'Background Correct': self.background_correct
        }
        self.background = {}
        self.sample_context = {}

    def set_params(self, params):
        self.analysis_type = params['type']
        self.density_name = params.get('biomass_signal')
        self.ref_name = params.get('ref_signal')
        self.bg_std_devs = number(params, 'bg_correction', 0)
        self.min_density = number(params, 'min_biomass', 0)
        self.n_doubling_times = number(params, 'ndt', 2)
        self.remove_data = bool(params.get('remove_data', False))
        self.smoothing_type = params.get('smoothing_type', 'savgol')
        self.smoothing_param1, self.smoothing_param2 = smoothing_widths(
            params, self.smoothing_type)
        self.degr = number(params, 'degr', 0.)
        self.eps_L = number(params, 'eps_L', 1e-7)
        self.n_gaussians = integer(params, 'n_gaussians', 20, 1)
        self.eps = number(params, 'eps', 0.01)
        self.chemical_id = params.get('analyte', None)
        self.chemical_id1 = params.get('analyte1', None)
        self.chemical_id2 = params.get('analyte2', None)
        self.bounds = [[0,0,0,0], [1,1,1,24]]
        self.function = params.get('function')

    def analyze_data(self, df):     
        # Is it necessary to remove background for this analysis?
        if remove_background[self.analysis_type]:
            df = self.bg_correct(df)
        # Apply analysis to dataframe
        analysis_func = self.analysis_funcs[self.analysis_type]
        df = analysis_func(df)
        return df

    def load_sample_context(self, df):
        # Resolve IDs in one query before the consumer splits the frame by
        # sample. Assay and medium names are not unique across studies.
        if remove_background[self.analysis_type]:
            samples = Sample.objects.filter(pk__in=df['Sample'].unique())
            self.sample_context = {
                pk: (assay, media) for pk, assay, media in
                samples.values_list('pk', 'assay_id', 'media_id')
            }

    def compute_background(self, assay_id, media_id):
        """Compute per-signal means and deviations on aligned control wells.

        The biomass baseline uses cell-free wells. The reporter baseline
        includes all vector-free wells in the same assay and medium.
        """
        s = Sample.objects.filter(assay_id=assay_id, media_id=media_id)
        samps_no_cells = s.filter(vector__isnull=True).filter(strain__isnull=True)
        samps_no_dna = s.filter(vector__isnull=True)
        meas_no_cells = get_measurements(samps_no_cells)
        meas_no_dna = get_measurements(samps_no_dna)

        if len(meas_no_cells) == 0 or len(meas_no_dna) == 0:
            print('No background data to subtract', flush=True)
            return {}, {}

        # Compute media background
        bg_media = {}
        grouped_meas = meas_no_cells.groupby('Signal_id')
        for name,data_meas in grouped_meas:
            vals = []
            grouped_samp = data_meas.groupby('Sample')
            for samp_id,data_samp in grouped_samp:
                data_samp = data_samp.sort_values('Time')
                vals.append(data_samp['Measurement'].values)
            vals = np.array(vals)
            bg_media[name] = (np.mean(vals, axis=0), np.std(vals, axis=0))

        # Reporter controls have no vector. They need not share a strain.
        bg_strain = {}
        grouped_meas = meas_no_dna.groupby('Signal_id')
        for name,data_meas in grouped_meas:
            vals = []
            grouped_samp = data_meas.groupby('Sample')
            for samp_id,data_samp in grouped_samp:
                data_samp = data_samp.sort_values('Time')
                vals.append(data_samp['Measurement'].values)
            vals = np.array(vals)
            bg_strain[name] = (np.mean(vals, axis=0), np.std(vals, axis=0))

        return bg_media,bg_strain

    def get_background(self, sample_id):
        if sample_id not in self.sample_context:
            # Direct analysis calls may not have preloaded the sample IDs.
            self.sample_context[sample_id] = Sample.objects.values_list(
                'assay_id', 'media_id').get(pk=sample_id)
        key = self.sample_context[sample_id]
        if key not in self.background:
            self.background[key] = self.compute_background(*key)
        return self.background[key]

    def bg_correct(self, df):
        # Empty dataframe to accumulate result
        meas_bg_corrected = pd.DataFrame()

        # Vector-free samples contribute controls but are excluded from results.
        if len(df)==0:
            print('bg_correct got empty dataframe', flush=True)
            return df
        meas = df.dropna(subset=['Vector'])
        if len(meas)==0:
            print('bg_correct got empty meas dataframe', flush=True)
            return meas

        # Loop over samples
        rows = []
        grouped_sample = meas.groupby('Sample')
        for samp_id,sample_data in grouped_sample:
            bg_media, bg_strain = self.get_background(samp_id)
            grouped_name = sample_data.groupby('Signal_id')   
            # Loop over measurement names
            for name,meas_data in grouped_name:
                meas_data = meas_data.sort_values('Time')
                time = meas_data['Time']
                vals = meas_data['Measurement'].values
                if name==self.density_name:
                    # Correct OD
                    bg_media_mean, bg_media_std = bg_media.get(name, (0.,0.))
                    vals_corrected = vals - bg_media_mean
                    if self.remove_data:
                        print('Correcting OD bg', flush=True)
                        print('Removing %d data points'%np.sum(vals_corrected < self.bg_std_devs*bg_media_std), flush=True)
                        vals_corrected[vals_corrected < np.maximum(self.bg_std_devs*bg_media_std, self.min_density)] = np.nan
                else:
                    # Correct fluorescence
                    bg_strain_mean, bg_strain_std = bg_strain.get(name, (0.,0.))
                    vals_corrected = vals - bg_strain_mean
                    if self.remove_data:
                        print('Correcting fluo bg', flush=True)
                        print('Removing %d data points'%np.sum(vals_corrected < self.bg_std_devs*bg_strain_std), flush=True)
                        vals_corrected[vals_corrected < self.bg_std_devs*bg_strain_std] = np.nan

                # Remove all data at times earlier than the last NaN
                idx = np.where(np.isnan(vals_corrected[::-1]))[0]
                if len(idx)>0:
                    # Set all data before this time to NaN
                    vals_corrected[:len(vals_corrected)-idx[0]] = np.nan

                # Put values into dataframe
                meas_data = meas_data.assign(Measurement=vals_corrected)
                #meas_data['Measurement'] = vals_corrected
                rows.append(meas_data)

        if len(rows)>0:
            meas_bg_corrected = pd.concat(rows)
        # Remove data meeting correction criteria
        if len(meas_bg_corrected)>0:
            meas_bg_corrected = meas_bg_corrected.dropna(subset=['Measurement'])
        else:
            print("bg_correct returning empty dataframe", flush=True)
        return(meas_bg_corrected)

    # Analysis functions that compute timeseries from a dataframe with given keyword args
    # -----------------------------------------------------------------------------------
    def background_correct(self, df):
        # Nothing to do, already corrected background
        return df

    def velocity(self, df):
        '''
        Parameters:
        df = data frame to analyse
        pre_smoothing = Savitsky-Golay filter parameter (window size)
        post_smoothing = Savitsky-Golay filter parameter (window size)
        '''
        print(self.smoothing_param1, self.smoothing_param2, flush=True)
        
        result = pd.DataFrame()
        rows = []

        # Even widths round up. Use a valid pre-window (at least three)
        # because the interpolation below requires a smoothed series.
        _w1 = savgol_window(self.smoothing_param1)
        _w2 = savgol_window(self.smoothing_param2)

        if self.smoothing_type=='lowess':
            lowess = _lowess

        grouped_sample = df.groupby('Sample')
        n_samples = len(grouped_sample)
        # Loop over samples
        si = 1
        for samp_id, samp_data in grouped_sample:
            print('Computing velocity of sample %d of %d'%(si, n_samples), flush=True)
            si += 1
            for meas_name, data in samp_data.groupby('Signal_id'):
                data = data.sort_values('Time')
                time = data['Time'].values
                val = data['Measurement'].values
                
                if self.smoothing_type=='savgol':
                    min_data_pts = max(self.smoothing_param1, self.smoothing_param2)
                else:
                    min_data_pts = 2
                if len(val)>min_data_pts:
                    # Interpolation
                    ival = interp1d(time, val)
                    
                    # Savitzky-Golay filter
                    if self.smoothing_param1>0:
                        if self.smoothing_type=='savgol' and _w1 is not None:
                            sval = savgol_filter(val, _w1, 2, mode='interp')
                        elif self.smoothing_type=='lowess':
                            z = lowess(val, time, frac=self.smoothing_param1)
                            sval = z[:,1]

                    # Interpolation
                    sval = interp1d(time, sval)

                    # The derivative uses the raw series and unit sample spacing.
                    # See docs/analysis-smoothing-report.md before changing units.
                    velocity = np.gradient(ival(time), time) if _w1 is None else savgol_filter(
                        ival(time), _w1, 2, deriv=1, mode='interp')
    
                    # Final Savitzky-Golay filtering of expression rate profile
                    if self.smoothing_param2>0:
                        if self.smoothing_type=='savgol' and _w2 is not None:
                            velocity = savgol_filter(velocity, _w2, 2, mode='interp')
                        elif self.smoothing_type=='lowess':
                            z = lowess(velocity, time, frac=self.smoothing_param2)
                            velocity = z[:,1]
                            
                    # Put result in dataframe
                    data = data.assign(Velocity=velocity)
                    rows.append(data)
        if len(rows)>0:
            result = pd.concat(rows)
        else:
            print('No rows to add to velocity dataframe', flush=True)

        return(result)

    def expression_rate_indirect(self, df):
        '''
        Parameters:
        df = data frame to analyse
        density_df = dataframe with density measurements
        pre_smoothing = Savitsky-Golay filter parameter (window size)
        post_smoothing = Savitsky-Golay filter parameter (window size)
        '''
        print(self.smoothing_param1, self.smoothing_param2, flush=True)
        density_df = get_biomass(df, self.density_name)
        density_df = self.bg_correct(density_df)
        if density_df.empty:
            return pd.DataFrame()

        result = pd.DataFrame()
        rows = []

        # Even widths round up. Use a valid pre-window (at least three)
        # because the interpolation below requires a smoothed series.
        _w1 = savgol_window(self.smoothing_param1)
        _w2 = savgol_window(self.smoothing_param2)

        if self.smoothing_type=='lowess':
            lowess = _lowess

        grouped_sample = df.groupby('Sample')
        n_samples = len(grouped_sample)
        # Loop over samples
        si = 1
        for samp_id, samp_data in grouped_sample:
            print('Computing indirect expression rate of sample %d of %d'%(si, n_samples), flush=True)
            si += 1
            for meas_name, data in samp_data.groupby('Signal_id'):
                data = data.sort_values('Time')
                time = data['Time'].values
                val = data['Measurement'].values
                density = density_df[density_df['Sample']==samp_id]
                density = density.sort_values('Time')
                density_val = density['Measurement'].values
                density_time = density['Time'].values
                
                if self.smoothing_type=='savgol':
                    min_data_pts = max(self.smoothing_param1, self.smoothing_param2)
                else:
                    min_data_pts = 2

                if len(val)>min_data_pts and len(density_val)>min_data_pts:
                    # Interpolation
                    ival = interp1d(time, val)
                    idensity = interp1d(density_time, density_val)

                    # Savitzky-Golay filter
                    if self.smoothing_param1>0:
                        if self.smoothing_type=='savgol' and _w1 is not None:
                            sval = savgol_filter(val, _w1, 2, mode='interp')
                            sdensity = savgol_filter(density_val, _w1, 2, mode='interp')
                        elif self.smoothing_type=='lowess':
                            z = lowess(val, time, frac=self.smoothing_param1)
                            sval = z[:,1]
                            z = lowess(density_val, density_time, frac=self.smoothing_param1)
                            sdensity = z[:,1]

                    # Interpolation
                    sval = interp1d(time, sval)
                    sdensity = interp1d(density_time, sdensity)

                    # Compute time range
                    tmin = max(time.min(), density_time.min())
                    tmax = min(time.max(), density_time.max())
                    time = time[ (time>=tmin) & (time<tmax)]

                    # Alignment excludes the upper endpoint and can leave
                    # fewer points than either rounded window requires.
                    if len(time) < max(2, _w1 or 0, _w2 or 0):
                        continue

                    # Reslice data to new time range
                    data = data[ (data.Time>=tmin) & (data.Time<tmax) ]

                    # Compute expression rate for time series
                    dt = np.mean(np.diff(time))
                    dvaldt = (np.gradient(ival(time), time) if _w1 is None else savgol_filter(
                        ival(time), _w1, 2, deriv=1, mode='interp')) / dt
                    ksynth = dvaldt / sdensity(time)
                    #dvaldt = sval.derivative()(time)
                    #ksynth = dvaldt / (sdensity(time) + 0.)

                    # Compute promoter activity d/dt(I/A)
                    #conc = sval(time) / sdensity(time)
                    #sconc = UnivariateSpline(time, conc, s=0, k=3)
                    #ksynth = sconc.derivative()(time)
    
                    # Final Savitzky-Golay filtering of expression rate profile
                    if self.smoothing_param2>0:
                        if self.smoothing_type=='savgol' and _w2 is not None:
                            ksynth = savgol_filter(ksynth, _w2, 2, mode='interp')
                        elif self.smoothing_type=='lowess':
                            z = lowess(ksynth, time, frac=self.smoothing_param2)
                            ksynth = z[:,1]
                    # Put result in dataframe
                    data = data.assign(Rate=ksynth)
                    rows.append(data)
        if len(rows)>0:
            result = pd.concat(rows)
        else:
            print('No rows to add to expression rate dataframe', flush=True)

        return(result)

    def expression_rate_direct(self, df):
        '''
        Parameters:
            df = data frame to analyse
            density_df = dataframe containing density (biomass) measurements
            degr = degradation rate of reporter protein
            eps_L = insignificant value for model fitting
        '''
        if len(df)==0:
            return(df)

        density_df = get_biomass(df, self.density_name)
        density_df = self.bg_correct(density_df)
        if len(density_df)==0:
            return density_df
        
        result = pd.DataFrame()
        rows = []

        grouped_sample = df.groupby('Sample')
        n_samples = len(grouped_sample)
        # Loop over samples
        si = 1
        for samp_id, samp_data in grouped_sample:
            print('Computing direct expression rate of sample %d of %d'%(si, n_samples), flush=True)
            si += 1
            for meas_name, data in samp_data.groupby('Signal_id'):
                data = data.sort_values('Time')
                time = data['Time']
                val = data['Measurement']
                density = density_df[density_df['Sample']==samp_id]
                density = density.sort_values('Time')
                density_val = density['Measurement']
                density_time = density['Time']

                if len(val)>1:
                    # Construct curves
                    fpt = time.values
                    fpy = val.values
                    cfp = wf.curves.Curve(x=fpt, y=fpy)
                    odt = density_time.values
                    ody = density_val.values
                    cod = wf.curves.Curve(x=odt, y=ody)
                    # Compute time range
                    od_xmin, od_xmax = cod.xlim()
                    cfp_xmin, cfp_xmax = cfp.xlim()
                    xmin = max(od_xmin, cfp_xmin)
                    xmax = min(od_xmax, cfp_xmax)
                    ttu = np.linspace(od_xmin, od_xmax, 100, endpoint=False)
                    # Fit model
                    try:
                        if meas_name==self.density_name:
                            ksynth, _, _, _, _ = wf.infer_growth_rate(cod, ttu, 
                                                                        eps_L=self.eps_L,
                                                                        positive=True)
                        else:
                            ksynth, _, _, _, _ = wf.infer_synthesis_rate_onestep(cfp, cod, ttu, 
                                                                                    degr=self.degr, eps_L=self.eps_L,
                                                                                    positive=True)
                        data = data.assign(Rate=ksynth(fpt))
                        rows.append(data)
                    except:
                        print('Fitting direct expression rates failed!', flush=True)

        if len(rows)>0:
            result = pd.concat(rows)
            result = result.dropna(subset=['Rate'])
        else:
            print('No rows to add to expression rate dataframe', flush=True)
        return(result)

    def expression_rate_inverse(self, df):
        '''
        Parameters:
            df = data frame to analyse
            density_df = dataframe containing density (biomass) measurements
            degr = degradation rate of reporter protein
            eps = Tikhoniv regularization parameter
            n_gaussians = number of gaussians in basis
        '''
        if len(df)==0:
            return(df)

        density_df = get_biomass(df, self.density_name)
        density_df = self.bg_correct(density_df)
        if len(density_df)==0:
            return density_df
        
        result = pd.DataFrame()
        rows = []

        grouped_sample = df.groupby('Sample')
        n_samples = len(grouped_sample)
        # Loop over samples
        si = 1
        for samp_id, samp_data in grouped_sample:
            print('Computing inverse expression rate of sample %d of %d'%(si, n_samples), flush=True)
            si += 1
            for meas_name, data in samp_data.groupby('Signal_id'):
                data = data.sort_values('Time')
                time = data['Time']
                val = data['Measurement']
                density = density_df[density_df['Sample']==samp_id]
                density = density.sort_values('Time')
                density_val = density['Measurement']
                density_time = density['Time']

                if len(val)>1:
                    # Construct curves
                    fpt = time.values
                    fpy = val.values
                    cfp = wf.curves.Curve(x=fpt, y=fpy)
                    odt = density_time.values
                    ody = density_val.values
                    cod = wf.curves.Curve(x=odt, y=ody)
                    # Compute time range
                    od_xmin, od_xmax = cod.xlim()
                    cfp_xmin, cfp_xmax = cfp.xlim()
                    xmin = max(od_xmin, cfp_xmin)
                    xmax = min(od_xmax, cfp_xmax)
                    ttu = np.linspace(od_xmin, od_xmax, 100, endpoint=False)
                    # Fit model
                    if meas_name==self.density_name:
                        ksynth = inverse.characterize_growth(
                            cod(ttu), 
                            ttu, 
                            n_gaussians=self.n_gaussians,
                            epsilon=self.eps)
                    else:
                        ksynth = inverse.characterize(
                            cfp(ttu), 
                            cod(ttu), 
                            ttu, 
                            gamma=self.degr, 
                            n_gaussians=self.n_gaussians,
                            epsilon=self.eps)
                    data = data.assign(Rate=ksynth(fpt))
                    rows.append(data)

        if len(rows)>0:
            result = pd.concat(rows)
            result = result.dropna(subset=['Rate'])
        else:
            print('No rows to add to expression rate dataframe', flush=True)
        return(result)

    # Analysis functions that compute value from a dataframe with given keyword args
    # ----------------------------------------------------------------------------------
    def mean_expression(self, df):
        """Return the mean expression per sample and signal name."""
        agg = {}
        for column_name in df.columns:
            if column_name!='Sample' and column_name!='Signal':
                agg[column_name] = 'first'
        agg['Measurement'] = 'mean'
        grouped_samples = df.groupby(['Sample', 'Signal'], as_index=False)
        mean = grouped_samples.agg(agg)
        mean.columns = ['Expression' if c=='Measurement' else c for c in mean.columns]
        return mean     

    def max_expression(self, df):
        """Return the maximum expression per sample and signal name."""
        agg = {}
        for column_name in df.columns:
            if column_name!='Sample' and column_name!='Signal':
                agg[column_name] = 'first'
        agg['Measurement'] = 'max'
        grouped_samples = df.groupby(['Sample', 'Signal'], as_index=False)
        maxx = grouped_samples.agg(agg)
        maxx.columns = ['Expression' if c=='Measurement' else c for c in maxx.columns]
        return maxx     

    def mean_velocity(self, df):
        """Return the mean velocity per sample and signal name."""
        df = self.velocity(df)
        if df.empty:
            return df
        agg = {}
        for column_name in df.columns:
            if column_name!='Sample' and column_name!='Signal':
                agg[column_name] = 'first'
        agg['Velocity'] = 'mean'
        grouped_samples = df.groupby(['Sample', 'Signal'], as_index=False)
        mean_expr = grouped_samples.agg(agg)
        return mean_expr    

    def max_velocity(self, df):
        """Return the maximum velocity per sample and signal name."""
        df = self.velocity(df)
        if df.empty:
            return df
        agg = {}
        for column_name in df.columns:
            if column_name!='Sample' and column_name!='Signal':
                agg[column_name] = 'first'
        agg['Velocity'] = 'max'
        grouped_samples = df.groupby(['Sample', 'Signal'], as_index=False)
        max_expr = grouped_samples.agg(agg)
        return max_expr    

    # Other analysis types that make different forms of resulting data
    # ----
    def induction_curve(self, df):
        """Locate the chosen chemical per sample before applying the nested function."""
        data = df[df['Chemical_id'].apply(lambda x: self.chemical_id in x)]
        if len(data)==0:
            # The data does not correspond to the specified chemicals
            return pd.DataFrame()
        chem_data = []
        for id, samp_data in data.groupby('Sample'):
            chem_ids = samp_data.Chemical_id.values[0]
            if len(chem_ids)==0:
                # The data does not correspond to the specified chemicals
                return pd.DataFrame()
            idx = np.where(np.array(chem_ids)==self.chemical_id)[0]
            if len(idx)==0:
                # The data does not correspond to the specified chemicals
                return pd.DataFrame()
            samp_data['Concentration'] = samp_data[f'Concentration{idx[0]+1}']
            chem_data.append(samp_data)
        chem_data = pd.concat(chem_data)
        analyzed_data = self.analysis_funcs[self.function](chem_data)
        return analyzed_data

    def kymograph(self, df):
        '''
        Compute kymograph for induced expression, x-axis=inducer concentration
        '''
        return self.induction_curve(df)

    def heatmap(self, df):
        '''
        Compute heatmap for two-input induced expression
        '''
        # Slice the data for the specified chemicals
        data = df[df['Chemical_id'].apply(lambda x: self.chemical_id1 in x)]
        data = data[data['Chemical_id'].apply(lambda x: self.chemical_id2 in x)]
        if len(data)==0:
            # The data does not correspond to the specified chemicals
            return pd.DataFrame()

        chem_data = []
        for id, samp_data in data.groupby('Sample'):
            # The chemicals in the sample
            chem_ids = samp_data.Chemical_id.values[0]
            if len(chem_ids)==0:
                # The data does not correspond to the specified chemicals
                return pd.DataFrame()

            # Find the relevant chemicals in the lists
            idx1 = np.where(np.array(chem_ids)==self.chemical_id1)[0]
            idx2 = np.where(np.array(chem_ids)==self.chemical_id2)[0]

            if len(idx1)==0 or len(idx2)==0:
                # The data does not correspond to the specified chemicals
                return pd.DataFrame()

            # New columns with the concentrations of each chemical
            samp_data['Concentration A'] = samp_data[f'Concentration{idx1[0]+1}']
            samp_data['Concentration B'] = samp_data[f'Concentration{idx2[0]+1}']
            chem_data.append(samp_data)
        chem_data = pd.concat(chem_data)
        # Analyze the data and return
        analyzed_data = self.analysis_funcs[self.function](chem_data)
        return analyzed_data

    def ratiometric_alpha(self, df):
        # Parameters:
        #   bounds = tuple of list of min and max values for  Gompertz model parameters
        #   df = dataframe of measurements including OD
        #   density_df = dataframe containing biomass measurements
        #   ndt = number of doubling times to extend exponential phase
        density_df = get_biomass(df, self.density_name)
        density_df = self.bg_correct(density_df)
        
        rows = []

        grouped_samples = df.groupby('Sample')
        for samp_id,data in grouped_samples:
            # input values for Gompertz model fit
            oddf = density_df[density_df['Sample']==samp_id]
            oddf = oddf.sort_values('Time')
            odt = oddf['Time'].values
            odval = oddf['Measurement'].values
            odt = odt[odval>0.]
            odval = odval[odval>0.]
            #y = np.log(odval[odval>0.]) - np.log(np.nanmin(odval[odval>0.]))

            # Fit Gompertz model
            #try:
            self.bounds = ([1e-2,0.01,0,-24], [1,4,2,24])
            z,_ = curve_fit(gompertz, odt, odval, bounds=self.bounds)
            #except:
            #    break
                
            y0 = z[0]
            ymax = z[1]
            A = np.log(ymax/y0)
            um = z[2]
            l = z[3]
            print('y0, ymax, um, l', y0, ymax, um, l, flush=True)

            # Compute time of peak growth
            tm = ((A/(np.exp(1)*um))+l)
            # Compute doubling time at peak growth
            dt = np.log(2)/um
            # Time range to consider exponential growth phase
            t1 = tm
            t2 = tm + self.n_doubling_times * dt

            # Compute alpha as slope of fluo vs od for each measurement name
            grouped_name = data.groupby('Signal_id')
            for name,data in grouped_name:
                # fluorescence measurements
                mdf = data[(data['Time']>=t1) & (data['Time']<=t2)]
                mdf = mdf.sort_values('Time')
                mval = mdf['Measurement'].values
                mt = mdf['Time'].values
                
                # od measurements
                oddf = oddf[(oddf['Time']>=t1)&(oddf['Time']<=t2)]
                oddf = oddf.sort_values('Time')
                odval = oddf['Measurement'].values
                odt = oddf['Time'].values
                
                if len(mt)>1 and len(odt)>1:
                    smval = interp1d(mt, mval, kind='linear', bounds_error=False)
                    sodval = interp1d(odt, odval, kind='linear', bounds_error=False)

                    tmin = max(odt.min(), mt.min())
                    tmax = min(odt.max(), mt.max())
                    times = np.linspace(tmin,tmax,100)

                    z = np.polyfit(sodval(times), smval(times), 1)
                    p = np.poly1d(z)

                    # Get slope as alpha
                    alpha = z[0]

                    # Get dataframe with single row containing alpha for this sample, name
                    data = data.iloc[0]
                    data['Alpha'] = alpha
                else:
                    data = data.iloc[0]
                    data['Alpha'] = np.nan
                # Append to list of rows to append to result
                rows.append(data)
        # Each item is a Series, unlike the frames collected for time series.
        # Rho needs one row per signal and a unique index for JSON export.
        return pd.DataFrame(rows).reset_index(drop=True)

    def ratiometric_rho(self, df):
        # Parameters:
        #   bounds = tuple of list of min and max values for  Gompertz model parameters
        #   df = dataframe of measurements including OD
        #   density_df = dataframe containing biomass measurements
        #   ref_df = dataframe containing reference measurements
        #   ndt = number of doubling times to extend exponential phase
        alpha = self.ratiometric_alpha(df)
        if len(alpha)==0:
            return(alpha)
        alpha_ref = alpha[alpha.Signal_id==self.ref_name]
        if len(alpha_ref)==0:
            return(alpha_ref)

        # Matched on Sample, not by position: alpha holds one row per sample
        # and signal against one per sample in alpha_ref, so lengths differ.
        ref = (
            alpha_ref[['Sample', 'Alpha']]
            .drop_duplicates('Sample')
            .rename(columns={'Alpha': 'AlphaRef'})
        )
        alpha = alpha.merge(ref, on='Sample', how='left')
        # A sample with no reference, or a zero reference, has no defined ratio.
        ref_vals = alpha['AlphaRef'].replace(0, np.nan)
        alpha = alpha.assign(Rho=alpha['Alpha'] / ref_vals).drop(columns=['AlphaRef'])

        return alpha
