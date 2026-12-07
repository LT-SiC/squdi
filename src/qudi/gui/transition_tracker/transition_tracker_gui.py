# -*- coding: utf-8 -*-

# GUI of the transition tracker (PySide6).
# Originally generated from the pi3diamond ui file 'transition_tracker.ui' with the PyQt5 UI code generator,
# and edited by hand since. The .ui file is loaded at runtime with gui_helpers.load_ui.
import datetime
import numpy as np
import os
# Import the Qt binding first: pyqtgraph picks its binding from what is already loaded.
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QFileDialog, QApplication, QHeaderView, QSpinBox,QComboBox
)
import pyqtgraph as pg

from qudi.core.connector import Connector
from qudi.core.module import GuiBase
from qudi.logic.qudip_enhanced.qtgui.gui_helpers import load_ui   # PySide6 replacement for uic.loadUi

import pandas as pd

import math

try:
    NA = pd.NA
except AttributeError:
    # pandas < 1.0
    NA = np.nan

from pyqtgraph import ScatterPlotItem, TextItem
from natsort import natsorted

import warnings

QUDI_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def nowstr():
    return datetime.datetime.now().strftime('%Y%m%d-h%Hm%Ms%S')


class CopyableTableWidget(QTableWidget):
    def keyPressEvent(self, event):
        if event.matches(QtGui.QKeySequence.StandardKey.Copy):
            selected_indexes = self.selectedIndexes()
            if selected_indexes:
                min_row = min(index.row() for index in selected_indexes)
                max_row = max(index.row() for index in selected_indexes)
                min_column = min(index.column() for index in selected_indexes)
                max_column = max(index.column() for index in selected_indexes)
                selected_cells = {
                    (index.row(), index.column()) for index in selected_indexes
                }
                rows = []
                for row in range(min_row, max_row + 1):
                    cells = []
                    for column in range(min_column, max_column + 1):
                        item = self.item(row, column)
                        cells.append(
                            item.text()
                            if (row, column) in selected_cells and item is not None
                            else ''
                        )
                    rows.append('\t'.join(cells))
                QApplication.clipboard().setText('\n'.join(rows))
                return
        super().keyPressEvent(event)


class CouplingTabWidget(QtWidgets.QTabWidget):
    def __init__(self, tt):
        super().__init__()
        self.couplings = tt.couplings

        # Tab for -3/2
        self.tab_m3_2 = CouplingTableWidget(
            tt,"m32"
        )
        self.addTab(self.tab_m3_2, "-3/2")

        # Tab for +3/2
        self.tab_p3_2 = CouplingTableWidget(
            tt,"p32"
        )
        self.addTab(self.tab_p3_2, "+3/2")

class CouplingTableWidget(QtWidgets.QWidget):
    """
    A live-editable square table widget showing couplings between spins.
    Supports missing entries, adding new spins, and auto-saving to HDF on edit.
    """
    def __init__(self, tt,subspace="m32"):
        super().__init__()
        self.subspace=subspace
        if subspace=="m32":
            self.df = tt.couplings.df_m3_2
        elif subspace=="p32":
            self.df = tt.couplings.df_p3_2

        self.spins=tt.couplings.spins

        # Build UI
        self.init_ui()
        self.populate_table()


    def init_ui(self):
        layout = QtWidgets.QVBoxLayout(self)
        # Control layout: only Add Spin
        ctrl_layout = QtWidgets.QHBoxLayout()
        self.btn_add = QtWidgets.QPushButton('Add Spin')
        self.btn_add.clicked.connect(self.add_spin)
        ctrl_layout.addWidget(self.btn_add)
        ctrl_layout.addStretch()
        layout.addLayout(ctrl_layout)

        # Table widget
        self.table = QtWidgets.QTableWidget()
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked |
            QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.itemChanged.connect(self.on_item_changed)
        layout.addWidget(self.table)

        self.setLayout(layout)
        self.setWindowTitle('Spin Couplings')
        self.resize(600, 600)

    def populate_table(self):
        n = len(self.spins)
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setRowCount(n)
        self.table.setColumnCount(n)
        self.table.setHorizontalHeaderLabels(self.spins)
        self.table.setVerticalHeaderLabels(self.spins)

        for row, i in enumerate(self.spins):
            for col, j in enumerate(self.spins):
                val = self.df.at[i, j]
                txt = '' if pd.isna(val) else str(val)
                item = QtWidgets.QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)

        self.table.blockSignals(False)

    def on_item_changed(self, item: QtWidgets.QTableWidgetItem):
        i = self.spins[item.row()]
        j = self.spins[item.column()]
        txt = item.text().strip()
        # Update DataFrame
        if txt == '':
            self.df.at[i, j] = np.nan
        else:
            try:
                self.df.at[i, j] = float(txt)
            except ValueError:
                QtWidgets.QMessageBox.warning(self, 'Invalid', f"Invalid value: {txt}")
                item.setText('')
                self.df.at[i, j] = np.nan
                return
        # Auto-save after edit
        self.save_to_hdf()

    def add_spin(self):
        text, ok = QtWidgets.QInputDialog.getText(self, 'New Spin', 'Enter new spin name:')
        if not ok or not text.strip():
            return
        new_spin = text.strip()
        if new_spin in self.spins:
            QtWidgets.QMessageBox.warning(self, 'Exists', f"Spin '{new_spin}' already exists.")
            return
        # Extend DataFrame with new row/column of nan
        self.spins.append(new_spin)
        self.df[new_spin] = np.nan
        self.df.loc[new_spin] = np.nan
        # Refresh UI and save
        self.populate_table()
        self.save_to_hdf()

    def save_to_hdf(self):
        print("Save hdf in gui")
        # Convert to long format, suppress pandas FutureWarning
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', FutureWarning)
            stacked = self.df.stack(dropna=False)
        df_long = stacked.reset_index()
        df_long.columns = ['spin_i', 'spin_j', 'coupling']
        df_long['coupling'] = df_long['coupling'].astype('float64')
        # Save
        df_long.to_hdf(QUDI_DIR + "/log/transition_tracker_log/couplings_df"+f"_{self.subspace}"+"_live.hdf", key='data', mode='w', format='table')

    def save_backup_hdf(self):
        # Convert to long format, suppress pandas FutureWarning
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', FutureWarning)
            stacked = self.df.stack(dropna=False)
        df_long = stacked.reset_index()
        df_long.columns = ['spin_i', 'spin_j', 'coupling']
        df_long['coupling'] = df_long['coupling'].astype('float64')
        # Save
        df_long.to_hdf(QUDI_DIR + "/log/transition_tracker_log/couplings_df"+f"_{self.subspace}"+"_backup.hdf", key='data', mode='w', format='table')
        df_long.to_hdf(QUDI_DIR + "/log/transition_tracker_log/couplings_log/couplings_df"+f"_{self.subspace}"+f"_log{nowstr()}.hdf", key='data', mode='w', format='table')
        
class DataFrameTableWidget(QtWidgets.QWidget):
    """
    Qt widget that shows and edits Register.df as a modified QTableWidget.
    It keeps GUI <-> Register separation: the widget receives a Register instance
    through 'tt.register' in your original code pattern. For direct use, pass
    an object with attribute .register pointing to a Register() instance.
    """

    def __init__(self, tt):
        """
        tt is expected to have attribute 'register' pointing to a Register instance.
        """
        super().__init__()
        # External model
        self.tt = tt
        self.register = getattr(tt, 'register')
        self.pg_labels={}
        if self.register is None:
            raise ValueError("tt.register must be a Register instance")

        # Work on the same DataFrame object (so external callers see changes).
        # If you prefer widget-local copy, call .copy() here.
        self.df = self.register.df

        # Ensure key columns exist and are strings (preserve NaN)
        for c in ['spin_name', 'subspace', 'dd_method']:
            if c not in self.df.columns:
                self.df[c] = None
            self.df[c] = self.df[c].astype(object).where(self.df[c].isnull(), self.df[c].astype(str))

        # Extra columns (keep order)
        self.extra_columns = [c for c in self.df.columns if c not in ['spin_name', 'subspace', 'dd_method']]

        # UI-maintained choices
        self.unique_spins = sorted(self.df['spin_name'].dropna().unique().tolist())
        self.subspace_choices = ['_none_'] + sorted(self.df['subspace'].dropna().unique().tolist())
        self.dd_method_choices = ['_none_'] + sorted(self.df['dd_method'].dropna().unique().tolist())
        # default filters for each spin: tuple (subspace_choice, dd_method_choice)
        self.spin_filters = {s: (self.subspace_choices[0], self.dd_method_choices[0]) for s in self.unique_spins}

        # Row metadata (parallel to table rows)
        self.row_infos = []  # list of dicts with 'type' key: 'control'|'data'|'new'

        # Guard while programmatically updating items
        self.updating = False

        # Build UI
        self._init_ui()
        # Fill table
        self.rebuild_tabs()

    # ----------------------------
    # UI building
    # ----------------------------
    def _init_ui(self):
        vlay = QtWidgets.QVBoxLayout(self)

        # Global controls row
        ctrl_layout = QtWidgets.QHBoxLayout()
        btn_add_spin = QtWidgets.QPushButton('Add spin')
        btn_add_spin.clicked.connect(self.add_spin)
        ctrl_layout.addWidget(btn_add_spin)

        ctrl_layout.addWidget(QtWidgets.QLabel('Global Subspace:'))
        self.global_sub = QtWidgets.QComboBox()
        self.global_sub.addItems(self.subspace_choices)
        ctrl_layout.addWidget(self.global_sub)

        ctrl_layout.addWidget(QtWidgets.QLabel('Global dd_method:'))
        self.global_dd = QtWidgets.QComboBox()
        self.global_dd.addItems(self.dd_method_choices)
        ctrl_layout.addWidget(self.global_dd)

        btn_add_col = QtWidgets.QPushButton("Add Column")
        btn_add_col.clicked.connect(self.add_column_dialog)
        ctrl_layout.addWidget(btn_add_col)


        btn_apply_global = QtWidgets.QPushButton('Apply Global')
        btn_apply_global.clicked.connect(self.apply_global_settings)
        ctrl_layout.addWidget(btn_apply_global)

        vlay.addLayout(ctrl_layout)

        # Table
        # self.table = QtWidgets.QTableWidget()
        # # Number of columns = two key columns + extra_columns + copy/add button column
        # ncols = 2 + len(self.extra_columns) + 1
        # self.table.setColumnCount(ncols)
        # headers = ['Subspace', 'dd_method'] + self.extra_columns + ['Copy/Add']
        # self.table.setHorizontalHeaderLabels(headers)
        # self.table.itemChanged.connect(self.on_item_changed)
        # self.table.setSortingEnabled(False)  # safer: avoid weird reordering while editing
        # #vlay.addWidget(self.table)

        self.spin_tabs = QtWidgets.QTabWidget()
        vlay.addWidget(self.spin_tabs)

        # --- Spectrum tabs using pyqtgraph ---
        self.spectrum_tabs = QtWidgets.QTabWidget()
        #vlay.addWidget(self.spectrum_tabs)

        self.subspaces_for_plot = ["3/2", "1/2", "-1/2", "-3/2"]
        self.pg_plots = {}

        pg.setConfigOptions(antialias=True)

        for sp in self.subspaces_for_plot:
            pw = pg.PlotWidget()
            pw.showGrid(x=True, y=True)
            pw.setLabel('bottom', 'detuning', 'MHz')
            pw.setLabel('left', 'amplitude', 'a.u.')

            self.pg_plots[sp] = pw
            self.spectrum_tabs.addTab(pw, sp)

        self.setWindowTitle('Register')
        self.spectrum_tabs.setMaximumHeight(250)
        #splitter = QtWidgets.QSplitter(QtCore.Qt.Vertical)
        #splitter.addWidget(self.table)
        #splitter.addWidget(self.spectrum_tabs)
        #splitter.setSizes([500, 100])       # initial ratio
        #splitter.setStretchFactor(0, 4)
        #splitter.setStretchFactor(1, 1)

        #vlay.addWidget(self.table)
        vlay.addWidget(self.spectrum_tabs)

        self.setLayout(vlay)

        self.spectrum_tabs.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed
        )

    def add_column_dialog(self):
        text, ok = QtWidgets.QInputDialog.getText(self, 'New Column', 'Column name:')
        if not ok or not text.strip():
            return

        col = text.strip()

        self.register.add_column(col)
        self.df = self.register.df

        self.extra_columns = [c for c in self.df.columns
                            if c not in ['spin_name','subspace','dd_method']]

        self.rebuild_tabs()


    def update_spectra(self):
        """
        Draw Gaussians (one per transition) grouped by subspace using pyqtgraph.
        center = detuning
        sigma from FWHM = 1/pi2_dur
        """
        for sp in self.subspaces_for_plot:
            pw = self.pg_plots[sp]
            pw.clear()

            df_sp = self.df[self.df["subspace"] == sp]
            if df_sp.empty:
                continue

            centers = pd.to_numeric(df_sp["detuning"], errors='coerce').dropna()
            if len(centers) == 0:
                continue

            xmin = min(centers)*1.1
            xmax = max(centers)*1.1

            x = np.linspace(xmin, xmax, 12000)

            label = pg.TextItem("", anchor=(0,1))
            pw.addItem(label)
            self.pg_labels[sp] = label

            for _, row in df_sp.iterrows():
                try:
                    det  = float(row.get("detuning", np.nan))
                    pi2  = float(row.get("pi2_dur", np.nan))
                    if np.isnan(det) or np.isnan(pi2) or pi2 == 0:
                        continue

                    # FWHM → sigma
                    fwhm = 1.0 / pi2
                    sigma = fwhm / (2*np.sqrt(2*np.log(2)))
                    y = np.exp(-0.5*((x-det)/sigma)**2)

                    # choose color by element
                    element = str(row.get("spin_name", ""))
                    if "C" in element.upper():
                        pen = pg.mkPen(pg.mkColor('#ff5555'))  # nice red
                    elif "SI" in element.upper():
                        pen = pg.mkPen(pg.mkColor('#5588ff'))  # nice blue
                    else:
                        pen = pg.mkPen('k', width=2)

                    pw.plot(x, y, pen=pen)

                    spin_name = str(row.get("spin_name", ""))
                    # find peak x,y (Gaussian peaks at detuning)
                    x_peak = det
                    y_peak = np.exp(-0.5*((0)/sigma)**2)  # = 1 actually, but keep general

                    anchor = ScatterPlotItem(
                        x=[x_peak], y=[y_peak],
                        pen=None, brush=None, size=10,
                        hoverSymbol='+',  # optional visible hover symbol
                    )

                    # attach name to object
                    anchor.spin_name = spin_name

                    # connect signals
                    def hover_event(points, plot_pw=pw, sp=sp, point_item=anchor):
                        if points:  # cursor on this point
                            self.pg_labels[sp].setText(point_item.spin_name)
                            self.pg_labels[sp].setPos(x_peak, y_peak)
                            self.pg_labels[sp].show()
                        else:
                            self.pg_labels[sp].hide()

                    anchor.hoverEvent = hover_event

                    pw.addItem(anchor)


                except Exception:
                    continue


    # ----------------------------
    # Table rebuild and helpers
    # ----------------------------
    def rebuild_tabs(self):
        """
        Rebuild all spin tabs from current self.df.
        Safe version: blocks signals and keeps string-only DataFrame.
        """
        # Ensure stable string df
        self.df = self.df.fillna('').astype(str)
        self.register.df = self.df

        self.spin_tabs.blockSignals(True)
        self.spin_tabs.clear()

        # Determine spin list safely
        if 'spin_name' not in self.df.columns:
            return

        self.unique_spins =natsorted(
            [s for s in self.df['spin_name'].unique() if s != '']
        )

        for spin in self.unique_spins:
            tab = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(tab)

            table = QtWidgets.QTableWidget()
            layout.addWidget(table)

            self.build_spin_table(table, spin)

            self.spin_tabs.addTab(tab, spin)

        self.spin_tabs.blockSignals(False)

        self.update_spectra()


    def rebuild_table(self):
        self.spin_tabs.clear()

        self.df = self.df.fillna('').astype(str)
        self.unique_spins = sorted(self.df['spin_name'].unique())

        for spin in self.unique_spins:
            tab = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(tab)

            table = QtWidgets.QTableWidget()
            layout.addWidget(table)

            self.build_spin_table(table, spin)

            self.spin_tabs.addTab(tab, spin)

        self.update_spectra()

    def build_spin_table(self, table, spin):
        df_spin = self.df[self.df['spin_name'] == spin]

        extra_cols = [c for c in self.df.columns
                    if c not in ['spin_name', 'subspace', 'dd_method']]

        headers = ['subspace', 'dd_method'] + extra_cols + ['Copy', 'Duplicate', '↑', '↓']
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)

        # +1 row for empty add-row
        table.setRowCount(len(df_spin) + 1)

        # Fill existing rows
        for r, (idx, rec) in enumerate(df_spin.iterrows()):

            table.setItem(r, 0, QtWidgets.QTableWidgetItem(rec['subspace']))
            table.setItem(r, 1, QtWidgets.QTableWidgetItem(rec['dd_method']))

            for c, col in enumerate(extra_cols):
                table.setItem(r, 2 + c,
                            QtWidgets.QTableWidgetItem(rec[col]))

            # Copy button
            btn_copy = QtWidgets.QPushButton("Copy")
            btn_copy.clicked.connect(
                lambda _, row=r, t=table: self.copy_row(t, row)
            )
            table.setCellWidget(r, 2 + len(extra_cols), btn_copy)

            # Duplicate button
            btn_dup = QtWidgets.QPushButton("Duplicate")
            btn_dup.clicked.connect(
                lambda _, i=idx: self.duplicate_df_row(i)
            )
            table.setCellWidget(r, 3 + len(extra_cols), btn_dup)

            # Swap Up
            btn_up = QtWidgets.QPushButton("↑")
            btn_up.clicked.connect(
                lambda _, i=idx: self.swap_row(i, direction="up")
            )
            table.setCellWidget(r, 4 + len(extra_cols), btn_up)

            # Swap Down
            btn_down = QtWidgets.QPushButton("↓")
            btn_down.clicked.connect(
                lambda _, i=idx: self.swap_row(i, direction="down")
            )
            table.setCellWidget(r, 5 + len(extra_cols), btn_down)

            if r == 0:
                btn_up.setEnabled(False)

            if r == len(df_spin) - 1:
                btn_down.setEnabled(False)



        # --- Empty Add Row ---
        add_row = len(df_spin)

        sub_edit = QtWidgets.QLineEdit()
        sub_edit.setPlaceholderText("subspace")
        table.setCellWidget(add_row, 0, sub_edit)

        dd_edit = QtWidgets.QLineEdit()
        dd_edit.setPlaceholderText("dd_method")
        table.setCellWidget(add_row, 1, dd_edit)

        for c in range(len(extra_cols)):
            table.setItem(add_row, 2 + c,
                        QtWidgets.QTableWidgetItem(""))

        btn_add = QtWidgets.QPushButton("Add")
        btn_add.clicked.connect(
            lambda _, t=table, s=spin: self.add_row_from_table(t, s)
        )
        table.setCellWidget(add_row, 2 + len(extra_cols), btn_add)

        table.itemChanged.connect(
            lambda item, s=spin, t=table: self.on_spin_table_changed(item, s, t)
        )



    def swap_row(self, df_index, direction="up"):
        """
        Swap a row with the previous or next row
        inside the same spin group.
        """

        spin = self.df.at[df_index, 'spin_name']

        # Get indices of this spin in current order
        spin_indices = self.df.index[
            self.df['spin_name'] == spin
        ].tolist()

        if df_index not in spin_indices:
            return

        pos = spin_indices.index(df_index)

        if direction == "up" and pos == 0:
            return

        if direction == "down" and pos == len(spin_indices) - 1:
            return

        if direction == "up":
            other_index = spin_indices[pos - 1]
        else:
            other_index = spin_indices[pos + 1]

        # Swap row contents (not indices!)
        temp = self.df.loc[df_index].copy()
        self.df.loc[df_index] = self.df.loc[other_index]
        self.df.loc[other_index] = temp

        self.register.df = self.df
        print("call from swap_row")
        self.register.save_to_hdf()

        self.rebuild_tabs()


    def on_spin_table_changed(self, item, spin, table):
        row = item.row()
        col = item.column()

        extra_cols = [c for c in self.df.columns
                    if c not in ['spin_name', 'subspace', 'dd_method']]

        # Ignore add-row
        if row >= len(self.df[self.df['spin_name'] == spin]):
            return

        df_spin = self.df[self.df['spin_name'] == spin]
        df_index = df_spin.index[row]

        if col == 0:
            self.df.at[df_index, 'subspace'] = item.text()
        elif col == 1:
            self.df.at[df_index, 'dd_method'] = item.text()
        else:
            colname = extra_cols[col - 2]
            self.df.at[df_index, colname] = item.text()

        self.register.df = self.df
        print("call from on_spin_table_changed")
        self.register.save_to_hdf()
        self.update_spectra()


    def _on_control_changed(self, spin, which, combobox):
        """Update spin_filters and rebuild table."""
        cur_sub, cur_dd = self.spin_filters.get(spin, (self.subspace_choices[0], self.dd_method_choices[0]))
        if which == 'subspace':
            cur_sub = combobox.currentText()
        else:
            cur_dd = combobox.currentText()
        self.spin_filters[spin] = (cur_sub, cur_dd)
        self.rebuild_tabs()

    # ----------------------------
    # Event handlers
    # ----------------------------
    def on_item_changed(self, item):
        if self.updating:
            return

        row = item.row()
        col = item.column()

        if row >= len(self.row_infos):
            return

        info = self.row_infos[row]
        if info.get('type') != 'data':
            return

        if not (2 <= col < 2 + len(self.extra_columns)):
            return

        field = self.extra_columns[col - 2]
        idx = info['df_idx']

        txt = item.text().strip()

        try:
            # ALWAYS store as string
            self.df.at[idx, field] = txt
            self.register.df = self.df
            print("call from on item changed")
            self.register.save_to_hdf()
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Write error", str(exc))


        self.update_spectra()

    # ----------------------------
    # Copy / Add helpers
    # ----------------------------
    def copy_row(self, table, row):
        texts = []

        for col in range(table.columnCount() - 2):
            widget = table.cellWidget(row, col)
            if isinstance(widget, QtWidgets.QLineEdit):
                texts.append(widget.text())
            else:
                item = table.item(row, col)
                texts.append(item.text() if item else "")

        text = "\n".join(texts)

        QtWidgets.QApplication.clipboard().setText(text)
        QtWidgets.QMessageBox.information(self, "Copied", text)


    def duplicate_df_row(self, df_index):
        new_row = self.df.loc[df_index].copy()

        self.df = pd.concat(
            [self.df, pd.DataFrame([new_row])],
            ignore_index=True
        )

        self.register.df = self.df
        print("call from duplicate")
        self.register.save_to_hdf()
        self.rebuild_tabs()

    def add_row_from_table(self, table, spin):
        row = table.rowCount() - 1

        sub_widget = table.cellWidget(row, 0)
        dd_widget = table.cellWidget(row, 1)

        sub = sub_widget.text().strip()
        dd = dd_widget.text().strip()

        if not sub or not dd:
            QtWidgets.QMessageBox.warning(self, "Missing",
                                        "subspace and dd_method required")
            return

        extra_cols = [c for c in self.df.columns
                    if c not in ['spin_name', 'subspace', 'dd_method']]

        rec = {
            'spin_name': spin,
            'subspace': sub,
            'dd_method': dd
        }

        for i, col in enumerate(extra_cols):
            item = table.item(row, 2 + i)
            rec[col] = item.text() if item else ''

        self.df = pd.concat(
            [self.df, pd.DataFrame([rec])],
            ignore_index=True
        )

        self.register.df = self.df
        print("call from add row")
        self.register.save_to_hdf()
        self.rebuild_tabs()


    def add_spin(self):
        """
        Prompt for new spin name and add default 4-subspace entries (same behaviour as original).
        This function modifies the Register.df and persists it.
        """
        text, ok = QtWidgets.QInputDialog.getText(self, 'New Spin', 'Enter new spin name:')
        if not ok:
            return
        new_spin = text.strip()
        if not new_spin:
            return
        if new_spin in self.unique_spins:
            QtWidgets.QMessageBox.warning(self, 'Exists', "Spin '{}' already exists.".format(new_spin))
            return

        # Create default rows for given spin (same pattern as original)
        data = {
            "subspace": ["3/2", "1/2", "-1/2", "-3/2"],
            "spin_name": [new_spin] * 4,
            "dd_method": ["knillpi"] * 4
        }
        add_df = pd.DataFrame(data)

        # Ensure new columns exist in self.df (preserve schema)
        for c in add_df.columns:
            if c not in self.df.columns:
                self.df[c] = NA

        # Append and reset indices (preserve columns order)
        self.df = pd.concat([self.df, add_df], ignore_index=True, sort=False)
        # update external register reference and persist
        self.register.df = self.df
        print("call from add spin")
        self.register.save_to_hdf()

        # refresh choices and UI
        self.unique_spins.append(new_spin)
        self.spin_filters[new_spin] = (self.subspace_choices[0], self.dd_method_choices[0])
        # update available choices from new data
        self._refresh_choices_from_df()
        self.rebuild_tabs()

    def add_new(self, row, spin):
        """
        Add a new data row for 'spin' using values entered in the New-entry row
        at 'row'. Validates required fields and appends to DataFrame.
        """
        # Read subspace and dd from the line edits
        w_sub = self.table.cellWidget(row, 0)
        w_dd = self.table.cellWidget(row, 1)
        sub = w_sub.text().strip() if isinstance(w_sub, QtWidgets.QLineEdit) else ''
        dd = w_dd.text().strip() if isinstance(w_dd, QtWidgets.QLineEdit) else ''
        if not sub or not dd:
            QtWidgets.QMessageBox.warning(self, 'Missing', 'Enter both Subspace & dd_method')
            return

        rec = {'spin_name': spin, 'subspace': sub, 'dd_method': dd}
        # Collect extras from editable items
        for i, col in enumerate(self.extra_columns):
            it = self.table.item(row, 2 + i)
            txt = it.text().strip() if it else ''
            if txt == '':
                rec[col] = NA
            else:
                # Try numeric if likely numeric, else keep string
                try:
                    rec[col] = float(txt)
                except Exception:
                    rec[col] = txt

        # Append to df
        self.df = pd.concat([self.df, pd.DataFrame([rec])], ignore_index=True, sort=False)
        # Keep Register synced and save
        self.register.df = self.df
        print("call from add_new")
        self.register.save_to_hdf()

        # Update global choice lists
        self._refresh_choices_from_df()

        # rebuild UI to show new row and updated choices
        self.rebuild_tabs()

    def _refresh_choices_from_df(self):
        """Update the subspace/dd_method dropdown choices from current dataframe."""
        subs = sorted(self.df['subspace'].dropna().unique().tolist())
        dds = sorted(self.df['dd_method'].dropna().unique().tolist())
        self.subspace_choices = ['_none_'] + subs
        self.dd_method_choices = ['_none_'] + dds

        # Update global combo widgets while preserving selection if possible
        cur_s = self.global_sub.currentText() if self.global_sub.currentText() else '_none_'
        cur_d = self.global_dd.currentText() if self.global_dd.currentText() else '_none_'
        self.global_sub.blockSignals(True)
        self.global_sub.clear()
        self.global_sub.addItems(self.subspace_choices)
        if cur_s in self.subspace_choices:
            self.global_sub.setCurrentText(cur_s)
        self.global_sub.blockSignals(False)

        self.global_dd.blockSignals(True)
        self.global_dd.clear()
        self.global_dd.addItems(self.dd_method_choices)
        if cur_d in self.dd_method_choices:
            self.global_dd.setCurrentText(cur_d)
        self.global_dd.blockSignals(False)

    # ----------------------------
    # Utilities
    # ----------------------------
    def get_spin(self, spin_name, subspace, dd_method):
        """
        Return a DataFrame for spin_name filtered by subspace and dd_method.
        Signature preserved.
        """
        df2 = self.df[self.df['spin_name'] == spin_name]
        if subspace != '_none_':
            df2 = df2[df2['subspace'] == subspace]
        if dd_method != '_none_':
            df2 = df2[df2['dd_method'] == dd_method]
        return df2.copy()

    def apply_global_settings(self):
        gsub = self.global_sub.currentText()
        gdd = self.global_dd.currentText()
        for s in self.unique_spins:
            self.spin_filters[s] = (gsub, gdd)
        self.rebuild_tabs()


# ------------------ Qt Widget ------------------ #
class ChainFinderWidget(QWidget):
    """
    Qt widget that can be placed inside a tab.
    Provides:
      - CSV load
      - Threshold input
      - Max path length input
      - Target spin input
      - Table of results: Chain | Couplings | Expected time
    """

    def __init__(self, tt, parent=None):
        super().__init__(parent)
        self.df = None
        self.adj = None
        self.get_coupling = None
        self.threshold = 0.5
        self.max_len = None
        self.subspace="-3/2"
        self.tt=tt

        self._make_ui()
        if tt:
            self.load_csv(self.subspace)

    def _make_ui(self):
        layout = QVBoxLayout(self)

        # top row: load csv, threshold, max path length
        top = QHBoxLayout()

        top.addWidget(QLabel("Threshold (> Hz):"))
        self.threshold_input = QLineEdit(str(self.threshold))
        top.addWidget(self.threshold_input)

        top.addWidget(QLabel("Max path length (nodes, empty=unlimited):"))
        self.maxlen_input = QLineEdit("")
        top.addWidget(self.maxlen_input)

        layout.addLayout(top)

        # --- Subspace selection ---
        subspace_layout = QHBoxLayout()
        subspace_layout.addWidget(QLabel("Subspace:"))

        self.subspace_combo = QComboBox()
        self.subspace_combo.addItems(["-3/2", "+3/2"])
        self.subspace_combo.setCurrentText("-3/2")

        # update flag + refresh displayed results
        self.subspace_combo.currentTextChanged.connect(self.load_csv)

        subspace_layout.addWidget(self.subspace_combo)
        layout.addLayout(subspace_layout)

        # avoid spins
        row4 = QHBoxLayout()
        row4.addWidget(QLabel("Avoid spins (comma-separated):"))
        self.avoidspins_input = QLineEdit("")   # default empty = avoid none
        row4.addWidget(self.avoidspins_input)
        layout.addLayout(row4)


        # allowed starting spins
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("Allowed start spins (comma-separated):"))
        self.startspins_input = QLineEdit("Si1")   # default = Si1
        row3.addWidget(self.startspins_input)
        layout.addLayout(row3)

        # target + find
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Target spin:"))
        self.target_input = QLineEdit()
        row2.addWidget(self.target_input)
        self.find_btn = QPushButton("Find chains")
        self.find_btn.clicked.connect(self.on_find_clicked)
        row2.addWidget(self.find_btn)
        layout.addLayout(row2)




        # results table
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Chain", "Couplings", "Expected time (ms)"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        
    def load_csv(self,new_val):
        self.subspace = new_val
        try:
            df = [self.tt.couplings.df_m3_2,self.tt.couplings.df_p3_2][self.subspace=="+3/2"]
        except Exception as e:
            print("Failed to load df:", e)
            return
        # check square
        if list(df.index) != list(df.columns):
            print("CSV must be square with identical row/column labels (spins).")
            return
        self.df = df
        self.rebuild_graph()
        print(f"Loaded coupling matrix with {len(df)} spins")

    # # ----------------------------------------
    # #  Handle subspace change
    # # ----------------------------------------
    # def change_subspace(self, new_val):
    #     self.subspace = new_val
    #     self.update_results()   # re-run for consistent UI
    #     # (optional) print or log
    #     # print(f"Subspace changed to {self.subspace}")

    def get_allowed_start_spins(self):
        """
        Returns:
        - []  → meaning "allow all spins"
        - ["Si1", "Si2", ...] → user-specified starting spins
        """
        text = self.startspins_input.text().strip()

        # If empty → allow all spins
        if text == "":
            return []   # special flag: no restriction

        # Parse comma-separated list
        parts = [t.strip() for t in text.split(",") if t.strip() != ""]

        return parts

    def get_avoid_spins(self):
        """
        Returns:
        - [] → avoid nothing
        - ["Si5", "C2"] → avoid these spins
        """
        text = self.avoidspins_input.text().strip()
        if text == "":
            return []

        parts = [t.strip() for t in text.split(",") if t.strip() != ""]
        return parts



    def rebuild_graph(self):
        if self.df is None:
            return
        try:
            thr = float(self.threshold_input.text())
        except Exception:
            thr = 0.5
        self.threshold = thr
        # max length optional
        try:
            ml_text = self.maxlen_input.text().strip()
            if ml_text == "":
                self.max_len = None
            else:
                ml = int(ml_text)
                self.max_len = ml if ml > 0 else None
        except Exception:
            self.max_len = None
        self.adj, self.get_coupling = self.tt.couplings.build_graph_from_df(self.subspace, threshold=self.threshold)

    def on_find_clicked(self):
        if self.subspace is None:
            print("Please load a coupling CSV first.")
            return
        self.rebuild_graph()
        target = self.target_input.text().strip()
        if target == "":
            print("Please enter a target spin.")
            return
        # if target not in self.df.index:
        #     print(f"Target '{target}' not found among spins.")
        #     return
        #paths = self.tt.couplings.find_all_simple_paths_to_target(self.adj, target, max_len=self.max_len)
        allowed_starts = self.get_allowed_start_spins()
        avoid_spins = self.get_avoid_spins()

        paths = self.tt.couplings.find_all_simple_paths_to_target(
            self.adj,
            target,
            max_len=self.max_len,
            allowed_starts=allowed_starts,
            avoid_spins=avoid_spins,
        )

        results = []
        for p in paths:
            couplings, et_s = self.tt.couplings.chain_couplings_and_expected_time(p, self.get_coupling)
            if couplings is None:
                continue
            results.append((p, couplings, et_s))
        # sort by expected time (ascending = faster), then by length
        results.sort(key=lambda x: (x[2] if x[2] is not None else float('inf'), len(x[0])))
        self.populate_table(results)

    def populate_table(self, results):
        self.table.setRowCount(0)
        for p, couplings, et_s in results:
            r = self.table.rowCount()
            self.table.insertRow(r)
            chain_str = "-".join(p)
            couplings_str = "-".join(self.tt.couplings.fmt_hz(c) for c in couplings)
            if et_s is None:
                time_str = "N/A"
            elif math.isinf(et_s):
                time_str = "Inf"
            else:
                time_str = f"{et_s * 1000.0:.2f}"
            self.table.setItem(r, 0, QTableWidgetItem(chain_str))
            self.table.setItem(r, 1, QTableWidgetItem(couplings_str))
            self.table.setItem(r, 2, QTableWidgetItem(time_str))

    


class window(QtWidgets.QMainWindow):
    """ Create the Main Window based on the *.ui file. """

    def __init__(self):
        # Get the path to the *.ui file
        super().__init__()
        # Load it
        this_dir = os.path.dirname(__file__)
        ui_file = os.path.join(this_dir, 'transition_tracker.ui')

        # Load it

        load_ui(ui_file, self)
        placeholder = self.summary_table
        layout = placeholder.parentWidget().layout()
        index = layout.indexOf(placeholder)
        layout.removeWidget(placeholder)
        self.summary_table = CopyableTableWidget(placeholder.parentWidget())
        self.summary_table.setObjectName('summary_table')
        layout.insertWidget(index, self.summary_table)
        layout.setStretch(layout.indexOf(self.tabWidget), 1)
        placeholder.deleteLater()

class TransitionTrackerGui(GuiBase):
    transition_tracker_logic = Connector(interface="TransitionTracker") #class name

    def on_activate(self):
        self._mw = window()    # created here (not in __init__), so every activation gets a fresh window
        self._transition_tracker = self.transition_tracker_logic()

        self._mw.setObjectName("window")
        self._mw.resize(1200, 880)
        self._mw.setWindowOpacity(1.0)
        self._mw.setAutoFillBackground(False)
        self._mw.summary_table.setColumnCount(2)
        self._mw.summary_table.setHorizontalHeaderLabels(["Parameter", "Value"])
        self._mw.summary_table.verticalHeader().setVisible(False)
        self._mw.summary_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self._mw.summary_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self._mw.summary_table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self._mw.summary_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectItems
        )
        self._mw.summary_table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self._mw.summary_table.setMaximumWidth(340)
        #self.button = QtWidgets.QPushButton('start')
        #self._mw.addItem(self.button)
        self.remove_next_script_button = QtWidgets.QPushButton(self._mw)
        self.remove_next_script_button.setGeometry(QtCore.QRect(680, 970, 761, 31))
        self.remove_next_script_button.setObjectName("remove_next_script_button")


        target_tab = self._mw.tabWidget.widget(1)
        self.register_table=DataFrameTableWidget(self._transition_tracker)

        # Set a layout for the tab if it doesn't already have one
        if not target_tab.layout():
            layout = QtWidgets.QVBoxLayout(target_tab)
            target_tab.setLayout(layout)
        else:
            layout = target_tab.layout()

        layout.addWidget(self.register_table)

        target_tab = self._mw.tabWidget.widget(2)
        self.couplings_table=CouplingTabWidget(self._transition_tracker)

        # Set a layout for the tab if it doesn't already have one
        if not target_tab.layout():
            layout = QtWidgets.QVBoxLayout(target_tab)
            target_tab.setLayout(layout)
        else:
            layout = target_tab.layout()

        layout.addWidget(self.couplings_table)

        target_tab = self._mw.tabWidget.widget(3)
        self.find_chain_tab=ChainFinderWidget(self._transition_tracker)

        # Set a layout for the tab if it doesn't already have one
        if not target_tab.layout():
            layout = QtWidgets.QVBoxLayout(target_tab)
            target_tab.setLayout(layout)
        else:
            layout = target_tab.layout()

        layout.addWidget(self.find_chain_tab)


        self._transition_tracker.update_tt_nuclear_gui.connect(self.update_gui_nuclear)
        self._transition_tracker.update_tt_electron_gui.connect(self.update_gui_electron)
        
        self.update_gui_electron()
        self.update_gui_nuclear()
        #self.retranslateUi(self._mw)
        #QtCore.QMetaObject.connectSlotsByName(self._mw)
        self.show()

    def show(self):
        """ Make window visible and put it above all other windows.
        """
        QtWidgets.QMainWindow.show(self._mw)
        self._mw.activateWindow()
        self._mw.raise_()


    def on_deactivate(self):
        self._transition_tracker.register.save_backup_hdf()
        self.couplings_table.tab_m3_2.save_backup_hdf()
        self.couplings_table.tab_p3_2.save_backup_hdf()
        # disconnect, otherwise the slots would be connected twice after a re-activation
        self._transition_tracker.update_tt_nuclear_gui.disconnect(self.update_gui_nuclear)
        self._transition_tracker.update_tt_electron_gui.disconnect(self.update_gui_electron)
        self._mw.close()
        #TODO - clean the memory

    def update_gui_electron(self):
        values = (
            #("LO frequency", "{:.3f}".format(self._transition_tracker.current_local_oscillator_freq)),
            ("B field", "{:.9f}".format(self._transition_tracker.current_magnetic_field_vector[0])),
            ("Off-axis B field", "{:.9f}".format(self._transition_tracker.current_magnetic_field_vector[1])),
            ("MW mixing L", "{:.3f}".format(self._transition_tracker.mw_mixing_frequency_L)),
            ("MW mixing C", "{:.3f}".format(self._transition_tracker.mw_mixing_frequency_C)),
            ("MW mixing R", "{:.3f}".format(self._transition_tracker.mw_mixing_frequency_R)),
            ("Zero-field splitting (MHz)", "{:.2f}".format(self._transition_tracker.zero_field_splitting)),
            ("PLE A1 (V)", "{:.9f}".format(self._transition_tracker.ple_A1)),
            ("PLE A2 (V)", "{:.9f}".format(self._transition_tracker.ple_A2)),
        )
        table = self._mw.summary_table
        table.setRowCount(len(values))
        for row, (name, value) in enumerate(values):
            table.setItem(row, 0, QTableWidgetItem(name))
            table.setItem(row, 1, QTableWidgetItem(value))


    def update_gui_nuclear(self):
        column_names = ['name', 'current_frequency', 'ms_state', 'spin_type', 'start_level', 'end_level']
        print('update gui nulcear Transition Tracker')
        self._mw.script_queue_table.setColumnCount(len(column_names))
        self._mw.script_queue_table.clearSelection()
        self._mw.script_queue_table.clear()
        self._mw.script_queue_table.setHorizontalHeaderLabels(column_names)
        self._mw.script_queue_table.setEnabled(True)
        self._mw.script_queue_table.setRowCount(len(self._transition_tracker.transitions))
        for ridx, t in enumerate(self._transition_tracker.transitions):
            for cidx, attr_name in enumerate(column_names):
                new_item = QTableWidgetItem(str(getattr(t, attr_name)))
                self._mw.script_queue_table.setItem(ridx, cidx, new_item)

    def retranslateUi(self, window):
        _translate = QtCore.QCoreApplication.translate
        window.setWindowTitle(_translate("window", "Form"))
        self.remove_next_script_button.setText(_translate("window", "Remove next script"))
        self.set_stop_request_button.setText(_translate("window", "Set stop_request"))
        self._mw.summary_table.setHorizontalHeaderLabels(
            [_translate("window", "Parameter"), _translate("window", "Value")]
        )


#from logic.qudip_enhanced.qutip_enhanced.qtgui.custom_widgets import QTableWidgetEnhancedDrop