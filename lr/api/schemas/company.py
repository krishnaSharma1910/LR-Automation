from pydantic import BaseModel, ConfigDict


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    worksheet_name: str
    active: bool
    # Total active headcount, SPOCs included - unchanged meaning.
    participant_count: int
    # How many of participant_count are SPOCs - lets a caller show
    # "N participants, M SPOC" instead of one number that silently
    # bundles both together.
    spoc_count: int
