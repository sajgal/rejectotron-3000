# Rejectotron 3000

A personal tool for going through the clips of a DaVinci Resolve timeline and creating a new timeline without the unwanted ones.

## Language

**Clip**:
One already trimmed piece of footage on a timeline, together with its linked audio. It is judged as a whole.
_Avoid_: Shot, item, media

**Original timeline**:
The timeline whose **Clips** are being judged. Rejectotron 3000 never changes it. The user may edit it meanwhile.
_Avoid_: Source timeline, master

**Clean timeline**:
A new, numbered version of the **Original timeline** that holds its **Selected** and **Skipped** clips without gaps.
_Avoid_: Selects timeline, copy, export

**Decision**:
The yes or no given to one **Clip**. Texts for users may call it an answer.
_Avoid_: Rating, vote

**Selected**:
A **Clip** whose **Decision** is yes.
_Avoid_: Picked, approved

**Rejected**:
A **Clip** whose **Decision** is no. Only these are left out of the **Clean timeline**.
_Avoid_: Deleted, removed

**Skipped**:
A **Clip** without a **Decision**, whether it was passed over or not reached yet.
_Avoid_: Maybe, pending

**Unfinished timeline**:
A **Clean timeline** whose creation stopped before it was complete. It may still hold **Rejected** clips.
_Avoid_: Partial timeline, leftover, broken timeline
