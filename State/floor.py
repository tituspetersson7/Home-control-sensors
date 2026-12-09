"""Floor — a logical container for rooms on one level of a house."""


class Floor:
    """One level of a house.

    Holds its rooms, the doorways between them, and a draw function (provided
    by the floor factory in Floors/<House>/). draw() only renders the scene
    from existing state — it never mutates floor.rooms. State construction
    happens once in the factory.
    """

    def __init__(self, name, draw_fn=None):
        self.name = name
        self.rooms = []
        self.doorways = []
        self.draw_fn = draw_fn

    def add_room(self, room):
        self.rooms.append(room)

    def add_doorway(self, doorway):
        """Register a Doorway on the floor and on both rooms it joins."""
        self.doorways.append(doorway)
        doorway.room_a.doorways.append(doorway)
        doorway.room_b.doorways.append(doorway)

    def draw(self, scene, draw_panel):
        if self.draw_fn:
            self.draw_fn(self, scene, draw_panel)
