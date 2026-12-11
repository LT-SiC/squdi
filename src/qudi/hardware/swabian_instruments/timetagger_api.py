from os.path import join, getsize, isfile
from Swabian import TimeTagger

from qudi.core.configoption import ConfigOption
from qudi.core.module import Base


class TT(Base):
    _serial = ConfigOption("serial", None, missing="info")
    _hist = ConfigOption("hist", dict(), missing="warn")
    _corr = ConfigOption("corr", dict(), missing="warn")
    _time_diff = ConfigOption("time_diff", dict(), missing="warn")
    _count_between_markers = ConfigOption("count_between_markers", dict(), missing="warn")
    _counter = ConfigOption("counter", dict(), missing="warn")
    _combiner = ConfigOption("combiner", dict(), missing="warn")
    _apd_channels = ConfigOption("apd_channels", dict(), missing="info")
    _channels_params = ConfigOption("channels_params", dict(), missing="info")
    _remote_tagger_ip = ConfigOption("remote_tagger_ip", None, missing="info")
    _remote_tagger_port = ConfigOption("remote_tagger_port", None, missing="info")
    _port = ConfigOption("port", 12233, missing="info")
    _remote_channel = ConfigOption("remote_tagger_port", None, missing="info")
    _start_server = ConfigOption("start_server", bool, missing="info")
    set_conditional_filter = True

    """
    Example config.

    tagger:
        module.Class: 'swabian_instruments.timetagger_api.TT'
        counter:
            channels: [1,2]
            bin_width: 1000000000000
            n_values: 100

        hist:
            channel: 2
            trigger_channel: 5
            bins_width: 1000
            number_of_bins: 500

        corr:
            channel_start: 1
            channel_stop: 2
            bin_width: 1000
            number_of_bins: 1000

        combiner:
            channels: [1,2]

        test_channels: [] #[1,2,3,4,5,6,7]#[1,2, 4, -4]

        channels_params:
            6: # cwave internal scanner
                delay: 0
                trigger_level: 3
        """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.sample_rate = 50
        self.gated_counter_countbetweenmarkers = None

    def on_activate(self):
        try:
            if self._remote_tagger_ip is not None:
                print("Hello")
                self.tagger = TimeTagger.createTimeTaggerNetwork(f"{self._remote_tagger_ip}:{self._remote_tagger_port}")
                print("Connected to remote tagger _ 2")
            else:
                if self._serial is not None:
                    self.tagger = TimeTagger.createTimeTagger(self._serial)
                else:
                    self.tagger = TimeTagger.createTimeTagger()
                if self._start_server:
                    self.tagger.startServer(access_mode=TimeTagger.AccessMode.Control, port=self._port)
                self.log.info(f"Tagger initialization successful: {self.tagger.getSerial()}")

        except Exception as e:
            self.log.error(f"\nCheck if the TimeTagger device is being used by another instance. \n Error: {e}")
            Exception(f"\nCheck if the TimeTagger device is being used by another instance.")

        self._constraints = {"hist": self._hist, "corr": self._corr, "counter": self._counter}

        # set specified in the params.yaml channels params
        for channel, params in self._channels_params.items():
            channel = int(channel)
            if "delay" in params.keys():
                self.delay_channel(delay=params["delay"], channel=channel)
            if "trigger_level" in params.keys():
                self.tagger.setTriggerLevel(channel, params["trigger_level"])
            if "DeadTime" in params.keys():
                self.tagger.setDeadtime(channel,params['DeadTime'])

        # if self.set_conditional_filter:
        #     self.tagger.setConditionalFilter(trigger=self._hist["channels"],
        #                                     filtered=self._hist["trigger_channel"])
        # if self._combiner["channels"] is not None:
        #    self._combined_channels = self.combiner(self._combiner["channels"])

    def on_deactivate(self):
        pass

    # @remote_tagger
    def histogram(self, **kwargs):
        """
        The histogram takes default values from the params.yaml

        Besides, it is possible to set values:
        Example:
        channel=1, trigger_channel=5, bins_width=1000, numer_of_bins= 1000

        get data by hist.getData()
        """

        return TimeTagger.Histogram(self.tagger, kwargs["channel"], kwargs["trigger_channel"], kwargs["bin_width"], kwargs["number_of_bins"])

    # @remote_tagger
    def correlation(self, **kwargs):
        """
        The correlation takes default values from the params.yaml

        Besides, it is possible to set values:
        Example:
        channel_start=1, channel_stop=2, bins_width=1000, numer_of_bins= 1000

        get data by corr.getData()
        """

        return TimeTagger.Correlation(self.tagger, kwargs["channel_start"], kwargs["channel_stop"], kwargs["bin_width"], kwargs["number_of_bins"])

    # FIX!
    # @remote_tagger
    def delay_channel(self, channel, delay):
        self.tagger.setInputDelay(delay=delay, channel=channel)

    def dump(self, dumpPath, filtered_channels=None):
        if filtered_channels != None:
            self.tagger.setConditionalFilter(filtered=[filtered_channels], trigger=self.apdChans)
        return TimeTagger.Dump(self.tagger, dumpPath, self.maxDumps, self.allChans)

    # @remote_tagger
    def countrate(self, channels=None):
        """
        The countrate takes default values from the params.yaml
        get data by ctrate.getData()
        """
        if channels == None:
            channels = self._counter["channels"]
        return TimeTagger.Countrate(self.tagger, channels)

    # @remote_tagger
    def counter(self, **kwargs):
        """
        refresh_rate - number of samples per second:

        """
        return TimeTagger.Counter(self.tagger, kwargs["channels"], kwargs["bin_width"], kwargs["n_values"])

    #!FIX
    # @remote_tagger
    def combiner(self, channels):
        return TimeTagger.Combiner(self.tagger, channels)

    # TODO: Which count_between_markers function is correct? The one with the kwargs or the one without?
    # @remote_tagger
    def count_between_markers(self, click_channel, begin_channel, end_channel, n_values):
        return TimeTagger.CountBetweenMarkers(self.tagger, click_channel, begin_channel, end_channel, n_values)

    # @remote_tagger
    def count_between_markers(self, click_channel, begin_channel, end_channel, n_values):

        kwargs = {"click_channel": click_channel, "begin_channel": begin_channel, "n_values": n_values}

        if end_channel is not None:
            kwargs["end_channel"] = end_channel
        return TimeTagger.CountBetweenMarkers(self.tagger, **kwargs)

    def count_between_markers_nops(self, n_values=1):

        ## Adapted to work best with nuclear ops, might be rewritten with return statement, but takes time to see
        ## how it affects usage of the class.
        print("Setting the gated counter with n values", n_values)
        print("channels: start stop -- ", self._count_between_markers["begin_channel"], self._count_between_markers["end_channel"])
        print("click channel -- ", self._count_between_markers["click_channel"])
        # TODO parse the channels from kwargs, otherwise if not present keep default.
        # something liek this.  cl_ch = getattr(kwargs['cl_ch'], self._click_channel)
        print("TAGGER: APD", self._count_between_markers["click_channel"])
        self.gated_counter_countbetweenmarkers = TimeTagger.CountBetweenMarkers(
            self.tagger,
            click_channel=self._count_between_markers["click_channel"],
            begin_channel=self._count_between_markers["begin_channel"], #FIXME why works when hardcoded to 5 but not otherwise?
            end_channel=self._count_between_markers["end_channel"],
            n_values=n_values,
        )

    # @remote_tagger
    def time_differences(self, **kwargs):
        time_diff = dict(self._time_diff)
        time_diff.update(kwargs)
        return TimeTagger.TimeDifferences(
            self.tagger,
            click_channel=time_diff["click_channel"],
            start_channel=time_diff["start_channel"],
            next_channel=time_diff["next_channel"],
            binwidth=time_diff["binwidth"],
            n_bins=time_diff["n_bins"],
            n_histograms=time_diff["n_histograms"],
        )

    def write_into_file(self, filename, channels):
        return TimeTagger.FileWriter(self.tagger, filename, channels)
