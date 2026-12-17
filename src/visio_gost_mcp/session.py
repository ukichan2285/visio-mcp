"""
In-memory менеджер сессий блок-схем.

Хранит спецификацию ``FlowchartSpec`` и последний результат экспорта
(пути к .vsdx и .pdf) в оперативной памяти процесса MCP-сервера.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .flowchart_model import Edge, FlowchartSpec, Node


@dataclass
class FlowchartSession:
    """Одна сессия сборки блок-схемы."""

    session_id: str
    spec: FlowchartSpec
    last_result: dict[str, Any] = field(default_factory=dict)


class SessionManager:
    """Хранит активные сессии сборки блок-схем в рамках MCP-сервера."""

    def __init__(self) -> None:
        self._sessions: dict[str, FlowchartSession] = {}
        self._last_session_id: str | None = None

    def get(self, session_id: str | None = None) -> FlowchartSession:
        """Возвращает существующую сессию или поднимает KeyError с подсказкой."""
        sid = session_id or self._last_session_id or "default"
        if sid not in self._sessions:
            raise KeyError(
                f"Сессия '{sid}' не инициализирована. "
                "Сначала вызовите build_flowchart(...) или replace_spec(...)."
            )
        return self._sessions[sid]

    def create(self, session_id: str = "default") -> FlowchartSession:
        """Создаёт пустую сессию с заданным идентификатором."""
        session = FlowchartSession(session_id=session_id, spec=FlowchartSpec())
        self._sessions[session_id] = session
        self._last_session_id = session_id
        return session

    def get_or_create(self, session_id: str = "default") -> FlowchartSession:
        """Возвращает сессию или создаёт новую пустую."""
        if session_id in self._sessions:
            return self._sessions[session_id]
        return self.create(session_id)

    def replace_spec(self, session_id: str, spec: FlowchartSpec) -> FlowchartSession:
        """Полностью заменяет спецификацию сессии."""
        session = FlowchartSession(session_id=session_id, spec=spec)
        self._sessions[session_id] = session
        self._last_session_id = session_id
        return session

    def add_nodes(self, session_id: str, nodes: list[dict[str, Any]]) -> FlowchartSession:
        """Добавляет узлы к существующей сессии."""
        session = self.get(session_id)
        new_nodes = [Node(**n) for n in nodes]
        existing_ids = {n.id for n in session.spec.nodes}
        for n in new_nodes:
            if n.id in existing_ids:
                raise ValueError(f"Узел с id '{n.id}' уже существует в сессии")
        session.spec.nodes.extend(new_nodes)
        return session

    def add_edges(self, session_id: str, edges: list[dict[str, Any]]) -> FlowchartSession:
        """Добавляет рёбра к существующей сессии."""
        session = self.get(session_id)
        new_edges = [Edge(**e) for e in edges]
        session.spec.edges.extend(new_edges)
        # Валидация ссылок запускается принудительно.
        session.spec._check_references_and_ids()
        return session

    def remove_node(self, session_id: str, node_id: str) -> FlowchartSession:
        """Удаляет узел и все связанные с ним рёбра."""
        session = self.get(session_id)
        session.spec.nodes = [n for n in session.spec.nodes if n.id != node_id]
        session.spec.edges = [
            e
            for e in session.spec.edges
            if e.source != node_id and e.target != node_id
        ]
        return session

    def update_node(
        self,
        session_id: str,
        node_id: str,
        text: str | None = None,
        kind: str | None = None,
        rank: int | None = None,
        x_mm: float | None = None,
        y_mm: float | None = None,
        width_mm: float | None = None,
        height_mm: float | None = None,
    ) -> FlowchartSession:
        """Обновляет поля узла по id."""
        session = self.get(session_id)
        for node in session.spec.nodes:
            if node.id == node_id:
                if text is not None:
                    node.text = text
                if kind is not None:
                    node.kind = kind
                if rank is not None:
                    node.rank = rank
                if x_mm is not None:
                    node.x_mm = x_mm
                if y_mm is not None:
                    node.y_mm = y_mm
                if width_mm is not None:
                    node.width_mm = width_mm
                if height_mm is not None:
                    node.height_mm = height_mm
                # Перевалидируем kind и размеры.
                _ = Node(**node.model_dump())
                return session
        raise KeyError(f"Узел '{node_id}' не найден в сессии '{session_id}'")

    def update_edge(
        self,
        session_id: str,
        source: str,
        target: str,
        label: str | None = None,
        style: str | None = None,
        two_way: bool | None = None,
    ) -> FlowchartSession:
        """Обновляет первое найденное ребро source → target."""
        session = self.get(session_id)
        for edge in session.spec.edges:
            if edge.source == source and edge.target == target:
                if label is not None:
                    edge.label = label
                if style is not None:
                    edge.style = style
                if two_way is not None:
                    edge.two_way = two_way
                _ = Edge(**edge.model_dump())
                return session
        raise KeyError(
            f"Ребро {source} → {target} не найдено в сессии '{session_id}'"
        )

    def set_last_result(self, session_id: str, result: dict[str, Any]) -> None:
        """Сохраняет результат последнего экспорта (.vsdx/.pdf)."""
        session = self.get(session_id)
        session.last_result = result

    def list_session_ids(self) -> list[str]:
        """Возвращает список id активных сессий."""
        return list(self._sessions.keys())
