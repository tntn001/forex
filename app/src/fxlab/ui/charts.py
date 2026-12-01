"""Equity curve chart (QtCharts)."""

from __future__ import annotations

import pandas as pd
from PySide6.QtCharts import QChart, QChartView, QDateTimeAxis, QLineSeries, QValueAxis
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget


class EquityChart(QChartView):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setMinimumHeight(240)
        self.show_equity(pd.Series(dtype=float), "")

    def show_equity(self, equity: pd.Series, title: str) -> None:
        """``equity``: account value indexed by UTC time (shown in local time)."""
        chart = QChart()
        chart.setTitle(title)
        chart.legend().hide()
        series = QLineSeries()
        for when, value in equity.items():
            stamp = pd.Timestamp(when)  # type: ignore[arg-type]
            series.append(float(stamp.timestamp() * 1000), float(value))
        chart.addSeries(series)
        x_axis = QDateTimeAxis()
        x_axis.setFormat("yyyy-MM-dd")
        y_axis = QValueAxis()
        y_axis.setLabelFormat("%.0f")
        chart.addAxis(x_axis, Qt.AlignmentFlag.AlignBottom)
        chart.addAxis(y_axis, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(x_axis)
        series.attachAxis(y_axis)
        self.setChart(chart)

    def point_count(self) -> int:
        series = self.chart().series()
        return series[0].count() if series else 0  # type: ignore[attr-defined]
