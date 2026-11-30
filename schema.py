from pydantic import BaseModel

class TagUpdate(BaseModel):
	tags: dict[str,str]