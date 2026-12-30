# Built in imports.
import json
import logging
import asyncio
import io
import time
from django.db.models import Q
# Third Party imports.
import openpyxl as opxl
import numpy as np
import pandas as pd
from channels.db import database_sync_to_async
from channels.exceptions import DenyConnection
from channels.generic.websocket import AsyncWebsocketConsumer
# Scripts.
from .upload import *
from .models import *
from .util import *
from .visibility import visible_strains

empty_dna_names = ['none', 'None', '']


def resolve_strains(user, names):
    """Resolve all names before creating anything. A name alone may be ambiguous."""
    strains = dict.fromkeys(names)
    for strain in visible_strains(user).filter(name__in=strains):
        if strains[strain.name] is not None:
            raise ValueError(
                f'Ambiguous strain name {strain.name!r}. More than one visible '
                'strain has this name. Please use a unique strain name.')
        strains[strain.name] = strain
    for name, strain in strains.items():
        if strain is None:
            strains[name] = Strain.objects.create(owner=user, name=name, description='')
    return strains


@database_sync_to_async
def plate_strains(user, meta_dict):
    """Resolve the whole plate so a later ambiguity cannot leave earlier samples."""
    names = {}
    for well in meta_dict.columns:
        if str(meta_dict.loc['Media', well]).strip().upper() in ('NONE', 'NAN', ''):
            continue
        # The worksheet reader turns blank cells into numeric zero. Neither
        # is the explicit text "None" used for a strain-free well.
        cell = meta_dict.loc['Strains', well]
        if not isinstance(cell, str) or not any(part.strip() for part in cell.split(',')):
            raise ValueError(
                f'Expected text in Strains at {well}. Use the literal None '
                'for a strain-free well.')
        parts = (part.strip() for part in cell.split(','))
        names[well] = [part for part in parts if part and part.upper() != 'NONE']
    strains = resolve_strains(user, (name for group in names.values() for name in group))
    return {well: [strains[name] for name in group] for well, group in names.items()}


@database_sync_to_async
def fetch_measurements(params, signals, user):
    """Run the sample query and load measurements off the event loop."""
    return get_measurements(get_samples(params, user), signals)


@database_sync_to_async
def store_measurements(df, sample, signal, user):
    return upload_measurements(df, sample, signal, user)


logger = logging.getLogger(__name__)


class MeasurementsConsumer(AsyncWebsocketConsumer):
    """Read a filtered table or append observations to one existing sample.

    The inner table is a JSON string in both directions. Instrument files
    have a separate binary protocol in UploadConsumer.
    """

    async def connect(self):
        # Both branches of receive() scope to this.
        self.user = self.scope["user"]
        await self.accept()
        await self.channel_layer.group_add(
            "measurements",
            self.channel_name
        )

    async def receive(self, text_data):
        data = json.loads(text_data)
        if data['type'] == 'measurements':
            params = data['parameters']
            signals = params.get('signal')
            analysis_params = params.get('analysis')
            df = await fetch_measurements(params, signals, self.user)
            await self.send(text_data=json.dumps({
                'type': 'measurements',
                'data': df.to_json()
            }))
        elif data['type'] == 'upload':
            params = data['parameters']
            sample = params['sample']
            signal = params['signal']
            json_data = data['data']
            df = pd.read_json(json_data)
            try:
                await store_measurements(df, sample, signal, self.user)
            except NotWritable as e:
                await self.send(text_data=json.dumps({
                    'type': 'upload',
                    'data': 'error',
                    'error': str(e)
                }))
                return
            await self.send(text_data=json.dumps({
                'type': 'upload',
                'data': 'success'
            }))

    async def disconnect(self, message):
        await self.channel_layer.group_discard(
            "measurements",
            self.channel_name
        )
        
class UploadConsumer(AsyncWebsocketConsumer):
    """Import one assay per connection. See docs/api/index.html.md for frames.

    init_upload persists the assay, a binary frame supplies the file, then
    metadata maps labels to IDs in the order sent in input_requests.
    """

    def __init__(self, scope, **kwargs):
        super(UploadConsumer, self).__init__(scope, **kwargs)
        # for most attrs is not necessary to declared them, it is  
        # for having an idea of which parameters the instance has
        self.columns = [x+str(y) for x in ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'] for y in range(1,13)]
        self.meta_dict = {}
        self.assay_id = 0
        self.machine = ''
        self.signal_names = []
        self.wb = ''
        self.ws = ''
        self.ws_od = ''
        self.ws_fluo = ''
        self.dna_names = []
        self.binary_file = b''

    @database_sync_to_async
    def _load_user(self):
        return User.objects.get(username=self.scope["user"])

    @database_sync_to_async
    def _create_assay(self, data):
        # Only the owner may add assays. Public and shared studies are readable
        # but not writable, so ownership is the test here, not accessibility.
        try:
            study = Study.objects.get(id=data['study'], owner=self.user)
        except Study.DoesNotExist:
            raise NotWritable('Study not found or not writable by this user.')
        assay = Assay(study=study,
                      name=data['name'],
                      machine=self.machine,
                      description=data['description'],
                      temperature=float(data['temperature']))
        assay.save()
        return assay.id

    @database_sync_to_async
    def _signal_names_by_id(self, signal_ids):
        """Map each chosen signal ID to its registry name."""
        return {s_id: Signal.objects.get(id=s_id).name for s_id in signal_ids}

    async def connect(self):
        self.user = await self._load_user()
        await self.accept()
        await self.channel_layer.group_add(
            "upload",
            self.channel_name
        )

    async def initialize_upload(self, data):
        self.machine = data['machine']

        # create assay object and store id as attribute
        try:
            self.assay_id = await self._create_assay(data)
        except NotWritable as e:
            await self.send(text_data=json.dumps({
                    'type': 'error',
                    'data': str(e)
                }))
            return

        # Send message for receiving file
        await self.send(text_data=json.dumps({
                'type': 'ready_for_file',
                'data': {'assay_id': self.assay_id}
            }))


    async def read_binary(self, bin_data):
        ## IF MACHINE SYNERGY
        if 'synergy' in self.machine.lower():
            # load workbook, sheet containing data and extract metadata information
            self.binary_file = bin_data
            wb = opxl.load_workbook(filename=io.BytesIO(bin_data), data_only=True)
            self.wb = wb
            self.ws = wb['Data']
            self.signal_names = synergy_get_signal_names(self.ws)[:-1]
            self.meta_dict = synergy_load_meta(wb, self.columns)
            # get dnas and chemicals names to ask for metadata to the user
            dna_keys = [val for val in self.meta_dict.index if "DNA" in val]
            dna_lists = [list(np.unique(self.meta_dict.loc[k])) for k in dna_keys]
            self.dna_names = list(
                np.unique(
                    [dna for dna_list in dna_lists for dna in dna_list if dna not in empty_dna_names]
                    )
                )
            chem_names_file = [val for val in self.meta_dict.index if "chem" in val]


        ## IF MACHINE FLUOPI
        elif 'fluopi' in self.machine.lower():
            self.binary_file = bin_data
            data = json.loads(self.binary_file.decode())
            
            # dnas
            col_dnas = data['dnas']
            self.dna_names = list(np.unique(list(col_dnas.values())))
            # as for now, no chemicals are included
            chem_names_file = []
            # fluo per channel per colony
            fluo = data['Fluorescence Intensity']
            self.signal_names = list(fluo.keys())

        ## IF MACHINE BMG
        elif 'bmg' in self.machine.lower():
            self.binary_file = bin_data
            wb = opxl.load_workbook(filename=io.BytesIO(bin_data), data_only=True)
            self.wb = wb
            self.ws_od = wb['OD']
            self.ws_fluo = wb['Fluo']
            self.signal_names = bmg_get_signal_names(self.ws_od, self.ws_fluo)
            self.meta_dict = synergy_load_meta(wb, self.columns)
            # DNAs and Chemicals names
            # get dnas and chemicals names to ask for metadata to the user
            dna_keys = [val for val in self.meta_dict.index if "DNA" in val]
            dna_lists = [list(np.unique(self.meta_dict.loc[k])) for k in dna_keys]
            self.dna_names = list(
                np.unique(
                    [dna for dna_list in dna_lists for dna in dna_list if dna not in empty_dna_names]
                    )
                )
            chem_names_file = [val for val in self.meta_dict.index if "chem" in val]

        ## SEND CORRECT DATA DEPENDING ON THE FILE
        # Ask for dna, chemicals and signals
        await self.send(text_data=json.dumps({
                'type': 'input_requests',
                'data': {
                    'dna': self.dna_names,
                    'chemical': chem_names_file,
                    'signal': self.signal_names
                }
            }))


    async def parse_metadata(self, metadata):
        ## IF MACHINE SYNERGY
        if 'synergy' in self.machine.lower():
            # get dnas and inducers
            # construct signal_map ({signal_name: signal from machine})
            signal_names = await self._signal_names_by_id(metadata['signal'])
            signal_map = {self.signal_names[i]: signal_names[s_id]
                            for i, s_id in enumerate(metadata['signal'])}
            dna_map = {self.dna_names[idx]: dna_id 
                            for idx, dna_id in enumerate(metadata['dna'])}

            # load data from "Data" sheet as a DataFrame
            signal_names_aux = self.signal_names.copy()
            signal_names_aux.append('Results')
            dfs = synergy_load_data(self.ws, signal_names_aux, signal_map)
            
            signal_ids = {signal_map[name]: metadata['signal'][idx] 
                            for idx, name in enumerate(self.signal_names)}
            # upload data
            start = time.time()
            await self.upload_data(self.assay_id, self.meta_dict, dfs, metadata, signal_ids, dna_map)
            end = time.time()
        ## IF MACHINE BMG
        elif 'bmg' in self.machine.lower():
            # get dnas and inducers
            # construct signal_map ({signal_name: signal from machine})
            signal_names = await self._signal_names_by_id(metadata['signal'])
            signal_map = {self.signal_names[i]: signal_names[s_id]
                            for i, s_id in enumerate(metadata['signal'])}
            dna_map = {self.dna_names[idx]: dna_id 
                            for idx, dna_id in enumerate(metadata['dna'])}
            # load data from "Data" sheet as a DataFrame
            signal_names_aux = self.signal_names.copy()
            
            dfs = bmg_load_data(self.wb, signal_map, self.columns)

            signal_ids = {signal_map[name]: metadata['signal'][idx] 
                            for idx, name in enumerate(self.signal_names)}
            # upload data
            start = time.time()
            await self.upload_data(self.assay_id, self.meta_dict, dfs, metadata, signal_ids, dna_map)
            end = time.time()
        ## IF MACHINE FLUOPI
        elif 'fluopi' in self.machine.lower():
            data = json.loads(self.binary_file.decode())

            # time domain for the experiment
            time_serie = data['Times']
            # dnas
            col_dnas = data['dnas']
            # selected colonies when creating .json file with FluoPi's package
            sel_cols = data['Selected colonies']
            cols_in_assay = len(sel_cols)
            col_per_assay = len(sel_cols)
            # radius in time for each colony
            rad = data['Radius']
            # colony positions
            pos = data['pos']
            # fluo
            fluo = data['Fluorescence Intensity']
            # media
            media = data['media']
            # strain
            strain = data['strain']

            dna_map = {self.dna_names[idx]: dna_id for idx, dna_id in enumerate(metadata['dna'])}
            signal_map = {self.signal_names[idx]: signal_id for idx, signal_id in enumerate(metadata['signal'])}

            start = time.time()
            await self.fluopi_upload(self.assay_id, 
                        time_serie, 
                        sel_cols,
                        rad,
                        pos,
                        fluo,
                        self.dna_names,
                        media[0],
                        strain[0],
                        col_dnas,
                        dna_map,
                        signal_map)       
            
            end = time.time()
        await self.send(text_data=json.dumps({
                'type': 'creation_done'
            }))

    async def progress_update(self, progress):
        await self.send(text_data=json.dumps({
                'type': 'progress',
                'data': progress
            }))
        await asyncio.sleep(0)

    async def send_error(self, message):
        """Report a failure the client can display.

        Without this an exception killed the consumer silently: the socket
        closed, the frontend registered no onclose handler, and the metadata
        dialog simply never appeared with nothing said.
        """
        await self.send(text_data=json.dumps({'type': 'error', 'data': message}))

    async def receive(self, text_data=None, bytes_data=None):
        try:
            if text_data:
                data = json.loads(text_data)
                if data['type'] == 'init_upload':
                    await self.initialize_upload(data['data'])
                elif data['type'] == 'metadata':
                    await self.parse_metadata(data['data'])

            if bytes_data:
                await self.read_binary(bytes_data)
        except KeyError as e:
            # str(KeyError) is just the key name, which on its own reads as a
            # stray word rather than a message.
            await self.send_error(f'Missing required field: {e.args[0]}.')
        except (ValueError, TypeError) as e:
            # A worksheet that is absent or a cell that would not parse. Safe to
            # name, and naming it is what lets the user fix the file.
            await self.send_error(str(e))
        except Exception:
            # Anything else may carry internals, so report it without detail and
            # let it reach the server log.
            logger.exception('Upload failed')
            await self.send_error(
                'The upload failed. Please check the file and try again.')
        

    async def disconnect(self, code):
        await self.channel_layer.group_discard(
            "upload",
            self.channel_name
        )

    # TO DO: move part of this function to upload.py utils
    async def upload_data(self, assay_id, meta_dict, dfs, metadata, signal_ids, dna_map):
        columns = list(meta_dict.columns)
        meta_dnas = [k for k in list(meta_dict.index) if 'DNA' in k]
        meta_inds = [k for k in list(meta_dict.index) if 'chem' in k]
        strains = await plate_strains(self.user, meta_dict)
        for well_idx, well in enumerate(columns):
            created = await self._upload_well(assay_id, meta_dict, dfs, metadata,
                                              signal_ids, dna_map, well,
                                              meta_dnas, meta_inds, strains.get(well))
            if created:
                await self.progress_update((well_idx + 1) / len(columns))

    @database_sync_to_async
    def _upload_well(self, assay_id, meta_dict, dfs, metadata, signal_ids,
                     dna_map, well, meta_dnas, meta_inds, well_strains):
        """Create the sample and measurements for one well.

        Holds every database call for the well so it runs in a worker thread
        rather than on the event loop. Returns False for a skipped well.
        """
        # Only wells without media are skipped. [] means a strain-free sample.
        if well_strains is not None:
            existing_med = [i.name for i in Media.objects.all()]
            existing_sup = [(s.chemical.id, s.concentration) for s in Supplement.objects.all()]
            user_vectors = Vector.objects.filter(
                Q(owner=self.user) |
                Q(sample__assay__study__public=True) |
                Q(sample__assay__study__shared_with=self.user) |
                Q(sample__assay__study__owner=self.user)
            ).distinct()

            # create Media object
            s_media = meta_dict.loc['Media'][well]
            if s_media not in existing_med:
                media = Media(owner=self.user, name=s_media, description='')
                media.save()
            else:
                media = Media.objects.filter(name__exact=s_media)[0]
            
            # Vector
            # dna_map translates workbook labels to the selected registry IDs.
            
            # dna in this well (meta_dict.loc[meta_dnas][well])
            well_dnas = meta_dict.loc[meta_dnas][well]
            well_dna_ids = [dna_map[d] for d in well_dnas if d.lower()!='none']
            
            if len(well_dna_ids) > 0:
                well_dna_ids.sort()
                vector_ids = [v.id for v in user_vectors]
                vectors_dna_ids = []
                for v in user_vectors:
                    vector_dna_ids = [dna.id for dna in v.dnas.all()]
                    vector_dna_ids.sort()
                    vectors_dna_ids.append(vector_dna_ids)
                
                # Reuse a visible vector with the same collection of DNA IDs.
                if well_dna_ids in vectors_dna_ids:
                    idx = vectors_dna_ids.index(well_dna_ids)
                    vector_id = vector_ids[idx]
                    vector = Vector.objects.get(id=vector_id)
                else:
                    vector = Vector.objects.create(owner=self.user)
                    for dna_id in well_dna_ids:
                        vector.dnas.add(Dna.objects.get(id=dna_id))
                    # add names to vector
                    vector.name = '+'.join([d.name for d in vector.dnas.all()])
                    vector.save()
            else:
                vector = None

            # create chemicals and supplements
            # checking either len(metadata['chemical']) or len(meta_inds) > 0
            sample_supps = []
            if len(meta_inds) > 0:
                concs = [float(meta_dict.loc[meta_ind][well]) for meta_ind in meta_inds]
                for i, chem_id in enumerate(metadata['chemical']):
                    chemical = Chemical.objects.get(id=chem_id)
                    if concs[i] > 0.:
                        if (chemical.id, concs[i]) not in existing_sup:
                            # make func
                            conc_log = np.log10(concs[i])
                            if conc_log >= 0:
                                units = 'M'
                                cons_str= str(concs[i])
                            elif (conc_log < 0) and (conc_log) > -3:
                                if concs[i]*1e3 < 100:
                                    cons_str= f"{concs[i]*1e3:.2f}"
                                    units = 'mM'
                                else:
                                    cons_str= f"{concs[i]:.2f}"
                                    units = '\u03BCM'                      
                            elif (conc_log <= -3) and (conc_log) > -6:
                                if concs[i]*1e6 < 100:
                                    units = '\u03BCM'
                                    cons_str= f"{concs[i]*1e6:.2f}"
                                else:
                                    units = 'nM'
                                    cons_str= f"{concs[i]*1e3:.2f}"
                            elif (conc_log <= -6) and (conc_log) > -9:
                                if concs[i]*1e9 < 100:
                                    units = 'nM'
                                    cons_str= f"{concs[i]*1e9:.2f}"
                                else:
                                    units = 'pM'
                                    cons_str= f"{concs[i]*1e6:.2f}"
                            elif (conc_log <= -9) and (conc_log) > -12:
                                units = 'pM'
                                cons_str= f"{concs[i]*1e12:.2f}"
                            else:
                                # Below 1e-12 nothing matched, so units and
                                # cons_str stayed unbound and the Supplement
                                # name raised NameError mid-upload.
                                units = 'M'
                                cons_str = f"{concs[i]:.3e}"
                            sup = Supplement(owner=self.user,
                                            name=f"{chemical.name} = {cons_str} {units}", 
                                            chemical=chemical, 
                                            concentration=concs[i])
                            sup.save()
                        else:
                            sup = Supplement.objects.get(chemical=chemical, concentration=concs[i])
                        sample_supps.append(sup)
            
            # strain is many-to-many, so it is attached after save()
            samp = Sample(assay=Assay.objects.get(id=assay_id),
                            media=media,
                            vector=vector,
                            row=ord(well[0])-64,
                            col=well[1:])

            samp.save()
            # assign strains and supplements to sample
            for strain in well_strains:
                samp.strain.add(strain)
            for sup in sample_supps:
                samp.supplements.add(sup)

            # Data value for each well
            measurements = []
            for key, dfm in dfs.items():
                # TO DO: decide whether to check for user's signals or public ones
                signal = Signal.objects.filter(id=signal_ids[key])[0]
                #signal = Signal.objects.filter(Q(measurement__sample__assay__study__owner=self.user) & 
                #                               Q(name='OD')).distinct()[0]
                for i, value in enumerate(dfm[well]):
                    m_value = value
                    m_time = dfm['Time'].iloc[i]
                    m = Measurement(sample=samp, signal=signal, value=m_value, time=m_time)
                    measurements.append(m)
            Measurement.objects.bulk_create(measurements)
            return True
        else:
            return False

    @database_sync_to_async
    def _fluopi_get_media_strain(self, media, strain):
        """Resolve or create the media and strain for a FluoPi assay."""
        strain = resolve_strains(self.user, [strain])[strain]
        existing_med = [m.name for m in Media.objects.all()]

        # Media
        if media not in existing_med:
            media = Media(owner=self.user, name=media, description='')
            media.save()
        else:
            media = Media.objects.filter(name__exact=media)[0]

        return media, strain

    @database_sync_to_async
    def _fluopi_colony(self, assay_id, col, media, strain, pos, rad, fluo,
                       time_serie, col_dnas, dna_map, signal_map):
        """Create one colony's sample and build its measurements.

        Returns the unsaved Measurement objects so the caller can bulk create
        them once at the end, as before.
        """
        measurements = []
        # Vector
        # construct a list of lists, each containing the ids of the dnas
        # in each vector, for the requesting user
        user_vectors = Vector.objects.filter(
            Q(owner=self.user) |
            Q(sample__assay__study__public=True) |
            Q(sample__assay__study__shared_with=self.user) |
            Q(sample__assay__study__owner=self.user)
        ).distinct()
        vectors_dna_ids = []
        vector_ids = [v.id for v in user_vectors]
        for v in user_vectors:
            vector_dna_ids = [dna.id for dna in v.dnas.all()]
            vector_dna_ids.sort()
            vectors_dna_ids.append(vector_dna_ids)

        # dna in this colony (col_dnas[col])
        col_dna_ids = [dna_map[d] for d in col_dnas[str(col)]]
        col_dna_ids.sort()

        # if colony dnas already exist in a vector, we assign that object
        if col_dna_ids in vectors_dna_ids:
            idx = vectors_dna_ids.index(col_dna_ids)
            vector_id = vector_ids[idx]
            vector = Vector.objects.get(id=vector_id)
        else:
            vector = Vector.objects.create(owner=self.user)
            for dna_id in col_dna_ids:
                vector.dnas.add(Dna.objects.get(id=dna_id))
            # add names to vector
            vector.name = '+'.join([d.name for d in vector.dnas.all()])
            vector.save()     

        # FluoPi carries a single strain for the whole assay; strain is
        # many-to-many, so it is attached after save()
        samp = Sample(assay=Assay.objects.get(id=assay_id),
                                media=media,
                                vector=vector,
                                row=pos[str(col)][0],
                                col=pos[str(col)][1])
        samp.save()
        if strain is not None:
            samp.strain.add(strain)
        
        # area as OD
        # TO DO: Area Signal is created if not exists. Think on a better way
        try:
            od_signal = Signal.objects.get(name='Area')
        except Exception:
            od_signal = Signal(owner=self.user, name='Area', description='', color='')
            od_signal.save()
        
        for idx, r in enumerate(rad[str(col)]):
            mar = Measurement(sample=samp, signal=od_signal, value=(r**2)*np.pi, time=time_serie[idx])
            measurements.append(mar)
        
        # Fluo
        for f_name in fluo.keys():
            f_signal = Signal.objects.get(id=signal_map[f_name])
            for idx, val in enumerate(fluo[f_name][str(col)]):
                m = Measurement(sample=samp, signal=f_signal, value=val, time=time_serie[idx])
                measurements.append(m)
        return measurements

    @database_sync_to_async
    def _bulk_create_measurements(self, measurements):
        Measurement.objects.bulk_create(measurements)

    async def fluopi_upload(self, 
                            assay_id, 
                            time_serie, 
                            sel_cols,
                            rad,
                            pos,
                            fluo,
                            dna_names,
                            media,
                            strain,
                            col_dnas,
                            dna_map,
                            signal_map):
        media, strain = await self._fluopi_get_media_strain(media, strain)
        measurements = []
        for col_idx, col in enumerate(sel_cols):
            measurements += await self._fluopi_colony(
                assay_id, col, media, strain, pos, rad, fluo,
                time_serie, col_dnas, dna_map, signal_map)
            await self.progress_update((col_idx + 1) / len(sel_cols))
        await self._bulk_create_measurements(measurements)
