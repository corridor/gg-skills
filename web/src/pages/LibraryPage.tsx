import { getSkillCategories, getSkills } from "../api";
import { type LoadCategories, PAGE_SIZE, type SearchSkills, SkillLibrary } from "../components/SkillLibrary";

const apiSearch: SearchSkills = ({ q, ...rest }, offset, signal) =>
  getSkills(q, PAGE_SIZE, signal, { ...rest, offset });
const apiCategories: LoadCategories = (signal) => getSkillCategories(signal);

type Props = { search?: SearchSkills; loadCategories?: LoadCategories };

/** Every skill in the catalog. */
export function LibraryPage({ search = apiSearch, loadCategories = apiCategories }: Props) {
  return (
    <div className="library">
      <h1 className="sr-only">Skills</h1>
      <SkillLibrary search={search} loadCategories={loadCategories} />
    </div>
  );
}
